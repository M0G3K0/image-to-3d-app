import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from worker.execution import Execution, ExecutionRegistry, ExecutionStatus
from worker.mask_candidate import (
    CHECKPOINT_ENVIRONMENT_VARIABLE,
    CandidateInferenceError,
    MaskCandidateProcessor,
    Sam1VitBPredictorFactory,
)
from worker.server import CONTRACT_VERSION, create_server


class FakePredictor:
    def __init__(self, masks=None, scores=None, failure=None):
        self.masks = masks
        self.scores = scores
        self.failure = failure
        self.image = None
        self.point_coords = None
        self.point_labels = None
        self.multimask_output = None

    def set_image(self, image):
        self.image = image

    def predict(self, *, point_coords, point_labels, multimask_output):
        self.point_coords = point_coords
        self.point_labels = point_labels
        self.multimask_output = multimask_output
        if self.failure is not None:
            raise self.failure
        return self.masks, self.scores, None


class MaskCandidateTest(unittest.TestCase):
    def make_execution(self, root, *, include='[[1, 1]]', exclude='[[0, 3]]'):
        execution_id = str(uuid.uuid4())
        workspace = Path(root) / 'workspaces' / execution_id
        inputs = workspace / 'inputs'
        outputs = workspace / 'outputs'
        inputs.mkdir(parents=True)
        outputs.mkdir()
        source = inputs / 'source.jpg'
        image = Image.new('RGB', (4, 2), (20, 40, 60))
        exif = Image.Exif()
        exif[274] = 6
        image.save(source, format='JPEG', exif=exif)
        execution = Execution(
            execution_id=execution_id,
            processing_kind='mask_candidate',
            input_references={'image': 'inputs/source.jpg'},
            operation_conditions={'includePoints': include, 'excludePoints': exclude},
            workspace_directory=str(workspace),
        )
        return execution, source, outputs

    def test_include_and_exclude_points_return_best_candidate_separately(self):
        """含める点と除く点を渡し、推定スコアが最も高い別候補を返す。"""
        masks = np.asarray(
            [
                [[0, 0], [0, 0], [0, 0], [0, 0]],
                [[1, 0], [1, 0], [1, 0], [0, 0]],
                [[0, 1], [0, 1], [0, 1], [0, 1]],
            ],
            dtype=np.bool_,
        )
        predictor = FakePredictor(masks, np.asarray([0.2, 0.9, 0.4]))
        processor = MaskCandidateProcessor(predictor_factory=lambda: predictor)

        with tempfile.TemporaryDirectory() as temporary:
            execution, source, outputs = self.make_execution(temporary)
            source_before = source.read_bytes()
            references = processor(execution)

            self.assertEqual(references, ['outputs/mask-candidate.png'])
            self.assertEqual(predictor.image.shape, (4, 2, 3))  # EXIF orientation is applied before prompts.
            np.testing.assert_array_equal(predictor.point_coords, np.asarray([[1, 1], [0, 3]], dtype=np.float32))
            np.testing.assert_array_equal(predictor.point_labels, np.asarray([1, 0], dtype=np.int32))
            self.assertTrue(predictor.multimask_output)
            self.assertEqual(source.read_bytes(), source_before)
            with Image.open(outputs / 'mask-candidate.png') as candidate:
                self.assertEqual(candidate.mode, 'L')
                np.testing.assert_array_equal(np.asarray(candidate) > 0, masks[1])

    def test_invalid_prompt_fails_before_model_invocation(self):
        """画像外のクリックは推定依頼を失敗させ、モデルも出力も作らない。"""
        predictor = FakePredictor()
        with tempfile.TemporaryDirectory() as temporary:
            execution, _, outputs = self.make_execution(temporary, include='[[2, 1]]')
            registry = ExecutionRegistry(MaskCandidateProcessor(predictor_factory=lambda: predictor))
            _, snapshot = registry.submit(execution)
            snapshot = self.wait_for_terminal(registry, execution.execution_id)

            self.assertEqual(snapshot.status, ExecutionStatus.FAILED)
            self.assertEqual(snapshot.output_references, ())
            self.assertIsNone(predictor.image)
            self.assertEqual(list(outputs.iterdir()), [])

    def test_inference_failure_is_failed_with_no_candidate_output(self):
        """推定例外はFAILEDとなり、候補ファイル参照を返さない。"""
        predictor = FakePredictor(failure=RuntimeError('inference failed'))
        with tempfile.TemporaryDirectory() as temporary:
            execution, _, outputs = self.make_execution(temporary)
            registry = ExecutionRegistry(MaskCandidateProcessor(predictor_factory=lambda: predictor))
            registry.submit(execution)
            snapshot = self.wait_for_terminal(registry, execution.execution_id)

            self.assertEqual(snapshot.status, ExecutionStatus.FAILED)
            self.assertEqual(snapshot.output_references, ())
            self.assertEqual(list(outputs.iterdir()), [])

    def test_sam1_vit_b_factory_uses_selected_checkpoint_and_available_device(self):
        """SAM 1 ViT-Bのチェックポイントを登録し、利用可能な演算装置へ配置する。"""
        model = SimpleNamespace(devices=[])
        model.to = lambda device: model.devices.append(device)
        predictor = object()
        loaded_checkpoints = []
        registry = {'vit_b': lambda *, checkpoint: loaded_checkpoints.append(checkpoint) or model}
        torch = ModuleType('torch')
        torch.cuda = SimpleNamespace(is_available=lambda: False)
        sam_package = ModuleType('segment_anything')
        sam_package.sam_model_registry = registry
        sam_package.SamPredictor = lambda loaded: predictor if loaded is model else None
        with tempfile.NamedTemporaryFile() as checkpoint:
            factory = Sam1VitBPredictorFactory(checkpoint.name)
            with patch.dict(sys.modules, {'torch': torch, 'segment_anything': sam_package}):
                loaded_predictor = factory()

        self.assertIs(loaded_predictor, predictor)
        self.assertEqual(loaded_checkpoints, [checkpoint.name])
        self.assertEqual(model.devices, ['cpu'])

    def test_missing_checkpoint_is_reported_as_inference_error(self):
        """モデル重みが設定されない場合、代替マスクを返さず失敗する。"""
        with patch.dict(os.environ, {CHECKPOINT_ENVIRONMENT_VARIABLE: ''}):
            with self.assertRaises(CandidateInferenceError):
                Sam1VitBPredictorFactory()()

    def test_worker_api_reports_missing_model_as_failed_not_an_old_result(self):
        """未準備のモデルで推定すると既存候補を流用せずFAILEDを照会できる。"""
        with tempfile.TemporaryDirectory() as temporary, patch.dict(
            os.environ, {CHECKPOINT_ENVIRONMENT_VARIABLE: ''}
        ):
            secret = bytes(range(32))
            server = create_server(secret, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                execution_id = str(uuid.uuid4())
                workspace = Path(temporary) / 'workspaces' / execution_id
                (workspace / 'inputs').mkdir(parents=True)
                (workspace / 'outputs').mkdir()
                Image.new('RGB', (2, 2), (10, 20, 30)).save(workspace / 'inputs' / 'image.png')
                payload = json.dumps({
                    'executionId': execution_id,
                    'processingKind': 'mask_candidate',
                    'inputReferences': {'image': 'inputs/image.png'},
                    'operationConditions': {'includePoints': '[[0,0]]'},
                    'workspaceDirectory': str(workspace),
                })
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
                headers = {
                    'Content-Type': 'application/json',
                    'X-Contract-Version': CONTRACT_VERSION,
                    'X-Worker-Token': secret.hex(),
                }
                connection.request('POST', '/executions', payload, headers)
                response = connection.getresponse()
                self.assertEqual(response.status, 202)
                accepted = json.loads(response.read())
                self.assertEqual(accepted['status'], 'RUNNING')

                for _ in range(100):
                    connection.request('GET', f"/executions/{execution_id}", headers=headers)
                    result = connection.getresponse()
                    snapshot = json.loads(result.read())
                    if snapshot['status'] != 'RUNNING':
                        break
                    time.sleep(0.01)
                self.assertEqual(snapshot['status'], 'FAILED')
                self.assertEqual(snapshot['outputReferences'], [])
                self.assertEqual(list((workspace / 'outputs').iterdir()), [])
                connection.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    @staticmethod
    def wait_for_terminal(registry, execution_id):
        for _ in range(100):
            snapshot = registry.query(execution_id)
            if snapshot.status != ExecutionStatus.RUNNING:
                return snapshot
            time.sleep(0.01)
        raise AssertionError('worker execution did not finish')


if __name__ == '__main__':
    unittest.main()
