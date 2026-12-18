import {
  Camera,
  GridHelper,
  LineSegments,
  Mesh,
  MeshStandardMaterial,
  OrthographicCamera,
  PerspectiveCamera,
  Vector3,
} from 'three';
import { ThreeMeshScene } from './three-mesh-scene';
import { ViewportCameraControls } from './viewport-camera-controls';

const testObj = `
o colored-triangle
v 0 0 0 1 0 0
v 1 0 0 0 1 0
v 0 1 0 0 0 1
f 1 2 3
`;

describe('ThreeMeshScene', () => {
  it('単色陰影を初期表示にし、2種類のワイヤー表示へ切り替える', () => {
    const viewport = new ThreeMeshScene();
    viewport.loadObj(testObj);
    const mesh = findMesh(viewport);
    const wires = viewport.scene.children.filter((child) => child.name === 'mesh-wireframe');

    expect(viewport.displayMode).toBe('shaded');
    expect(mesh).toBeDefined();
    expect(mesh?.material).toBeInstanceOf(MeshStandardMaterial);
    expect((mesh?.material as MeshStandardMaterial).color.getHex()).toBe(0xb8c1ca);
    expect((mesh?.material as MeshStandardMaterial).vertexColors).toBe(false);
    expect(mesh?.visible).toBe(true);
    expect(wires).toHaveLength(1);
    expect(wires[0].visible).toBe(false);

    viewport.setDisplayMode('shaded-wire');
    expect(mesh?.visible).toBe(true);
    expect(wires[0].visible).toBe(true);

    viewport.setDisplayMode('wire-only');
    expect(mesh?.visible).toBe(false);
    expect(wires[0].visible).toBe(true);
    viewport.dispose();
  });

  it('参照グリッドだけを切り替え、メッシュを移動・変形しない', () => {
    const viewport = new ThreeMeshScene();
    viewport.loadObj(testObj);
    const mesh = findMesh(viewport);
    const grid = viewport.scene.children.find(
      (child): child is GridHelper => child instanceof GridHelper,
    );
    const position = mesh?.geometry.getAttribute('position');
    const verticesBefore = Array.from(position?.array ?? []);
    const modelPositionBefore = mesh?.position.toArray();
    const modelMatrixBefore = mesh?.matrix.elements.slice();

    expect(grid?.visible).toBe(true);
    viewport.setGridVisible(false);
    expect(grid?.visible).toBe(false);
    viewport.setGridVisible(true);
    expect(grid?.visible).toBe(true);
    expect(mesh?.position.toArray()).toEqual(modelPositionBefore);
    expect(mesh?.matrix.elements).toEqual(modelMatrixBefore);
    expect(Array.from(mesh?.geometry.getAttribute('position').array ?? [])).toEqual(verticesBefore);
    expect(viewport.scene.children.some((child) => child instanceof LineSegments)).toBe(true);
    viewport.dispose();
  });

  it('表示できる面がないOBJを拒否する', () => {
    const viewport = new ThreeMeshScene();

    expect(() => viewport.loadObj('v 0 0 0\n')).toThrow('OBJに表示可能な面がありません。');
    viewport.dispose();
  });

  it('6方向の定点視点とホーム・フィットを、投影を保って切り替える', () => {
    const viewport = new ThreeMeshScene();
    viewport.setViewportSize(800, 600);
    viewport.loadObj(testObj);
    viewport.setProjection('orthographic');
    const distanceBefore = viewport.cameraDistance;

    const views = [
      ['front', [0, 0, -1]],
      ['back', [0, 0, 1]],
      ['left', [-1, 0, 0]],
      ['right', [1, 0, 0]],
      ['top', [0, 1, 0]],
      ['bottom', [0, -1, 0]],
    ] as const;
    for (const [view, expected] of views) {
      viewport.setFixedView(view);
      expect(directionToCamera(viewport.camera, viewport.target).toArray()).toEqual(expected);
      expect(viewport.projection).toBe('orthographic');
      expect(viewport.cameraDistance).toBeCloseTo(distanceBefore);
    }

    viewport.setFixedView('front');
    const directionBeforeFit = directionToCamera(viewport.camera, viewport.target);
    viewport.pan(50, -20);
    expect(viewport.target.equals(new Vector3(0.5, 0.5, 0))).toBe(false);
    viewport.fitView();
    expect(viewport.target.toArray()).toEqual([0.5, 0.5, 0]);
    expect(directionToCamera(viewport.camera, viewport.target).toArray()).toEqual(
      directionBeforeFit.toArray(),
    );
    expect(viewport.projection).toBe('orthographic');
    viewport.pan(-10, 15);
    viewport.setHomeView();
    expect(viewport.target.toArray()).toEqual([0.5, 0.5, 0]);
    expect(viewport.projection).toBe('orthographic');
    expect(directionToCamera(viewport.camera, viewport.target).toArray()).not.toEqual([0, 0, -1]);
    viewport.dispose();
  });

  it('透視と正射影を切り替え、ズームとパンがカメラだけに作用する', () => {
    const viewport = new ThreeMeshScene();
    viewport.setViewportSize(1000, 700);
    viewport.loadObj(testObj);
    const originalDistance = viewport.cameraDistance;
    expect(viewport.projection).toBe('perspective');
    expect(viewport.camera).toBeInstanceOf(PerspectiveCamera);

    viewport.setProjection('orthographic');
    expect(viewport.projection).toBe('orthographic');
    expect(viewport.camera).toBeInstanceOf(OrthographicCamera);
    expect(viewport.cameraDistance).toBeCloseTo(originalDistance);
    viewport.zoom(-300);
    expect((viewport.camera as OrthographicCamera).zoom).toBeGreaterThan(1);
    viewport.setProjection('perspective');
    expect(viewport.projection).toBe('perspective');
    expect(viewport.cameraDistance).toBeGreaterThan(0);
    viewport.zoom(300);
    expect(viewport.cameraDistance).toBeGreaterThan(0);

    const targetBeforePan = viewport.target;
    const mesh = findMesh(viewport);
    const verticesBefore = Array.from(mesh?.geometry.getAttribute('position').array ?? []);
    viewport.pan(20, 10);
    expect(viewport.target.equals(targetBeforePan)).toBe(false);
    expect(Array.from(mesh?.geometry.getAttribute('position').array ?? [])).toEqual(verticesBefore);
    viewport.dispose();
  });

  it('離れたメッシュ片を含むとき、フィットとホームの対象点を全体の外接範囲中心に置く', () => {
    const viewport = new ThreeMeshScene();
    viewport.loadObj(`
      o main-piece
      v 0 0 0
      v 1 0 0
      v 0 1 0
      f 1 2 3
      o distant-piece
      v 9 0 0
      v 10 0 0
      v 9 1 0
      f 4 5 6
    `);

    expect(viewport.target.toArray()).toEqual([5, 0.5, 0]);
    viewport.pan(40, 10);
    viewport.fitView();
    expect(viewport.target.toArray()).toEqual([5, 0.5, 0]);
    viewport.pan(-20, 15);
    viewport.setHomeView();
    expect(viewport.target.toArray()).toEqual([5, 0.5, 0]);
    viewport.dispose();
  });

  it('左・中ドラッグ回転、右・Shift+中ドラッグパン、ホイールズームをビューポート内で受ける', () => {
    const viewport = new ThreeMeshScene();
    viewport.setViewportSize(800, 600);
    viewport.loadObj(testObj);
    const element = document.createElement('div');
    const render = vi.fn();
    const controls = new ViewportCameraControls(element, viewport, () => true, render);

    const initialDirection = directionToCamera(viewport.camera, viewport.target);
    dispatchPointer(element, 'pointerdown', { button: 0, clientX: 100, clientY: 100 });
    dispatchPointer(element, 'pointermove', { button: 0, clientX: 120, clientY: 110 });
    dispatchPointer(element, 'pointerup', { button: 0, clientX: 120, clientY: 110 });
    expect(directionToCamera(viewport.camera, viewport.target).equals(initialDirection)).toBe(
      false,
    );

    const directionBeforeMiddleRotate = directionToCamera(viewport.camera, viewport.target);
    dispatchPointer(element, 'pointerdown', { button: 1, clientX: 100, clientY: 100 });
    dispatchPointer(element, 'pointermove', { button: 1, clientX: 110, clientY: 115 });
    dispatchPointer(element, 'pointerup', { button: 1, clientX: 110, clientY: 115 });
    expect(
      directionToCamera(viewport.camera, viewport.target).equals(directionBeforeMiddleRotate),
    ).toBe(false);

    const targetBeforeRightPan = viewport.target;
    dispatchPointer(element, 'pointerdown', { button: 2, clientX: 100, clientY: 100 });
    dispatchPointer(element, 'pointermove', { button: 2, clientX: 115, clientY: 105 });
    dispatchPointer(element, 'pointerup', { button: 2, clientX: 115, clientY: 105 });
    expect(viewport.target.equals(targetBeforeRightPan)).toBe(false);

    const targetBeforeShiftPan = viewport.target;
    dispatchPointer(element, 'pointerdown', {
      button: 1,
      clientX: 100,
      clientY: 100,
      shiftKey: true,
    });
    dispatchPointer(element, 'pointermove', {
      button: 1,
      clientX: 105,
      clientY: 110,
      shiftKey: true,
    });
    dispatchPointer(element, 'pointerup', { button: 1, clientX: 105, clientY: 110 });
    expect(viewport.target.equals(targetBeforeShiftPan)).toBe(false);

    const distanceBeforeWheel = viewport.cameraDistance;
    const wheel = new WheelEvent('wheel', { deltaY: -100, cancelable: true });
    element.dispatchEvent(wheel);
    expect(viewport.cameraDistance).toBeLessThan(distanceBeforeWheel);
    expect(wheel.defaultPrevented).toBe(true);
    expect(render).toHaveBeenCalled();
    controls.dispose();
    viewport.dispose();
  });
});

function findMesh(viewport: ThreeMeshScene): Mesh | undefined {
  let found: Mesh | undefined;
  viewport.scene.traverse((object) => {
    if (object instanceof Mesh) found = object;
  });
  return found;
}

function directionToCamera(camera: Camera, target: Vector3): Vector3 {
  return camera.position.clone().sub(target).normalize();
}

function dispatchPointer(
  element: HTMLElement,
  type: string,
  values: { button: number; clientX: number; clientY: number; shiftKey?: boolean },
): void {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, ...values });
  Object.defineProperty(event, 'pointerId', { value: 1 });
  element.dispatchEvent(event);
}
