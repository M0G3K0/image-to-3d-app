"""Narrow file access helpers for a single backend-owned execution workspace."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Callable, BinaryIO


_SAFE_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')


class ExecutionWorkspace:
    """Resolve inputs and publish completed outputs inside one execution folder."""

    def __init__(self, directory: Path | str):
        self.directory = Path(directory)
        if not self.directory.is_absolute() or self.directory.is_symlink() or not self.directory.is_dir():
            raise ValueError('workspace must be an existing absolute directory')
        self.inputs = self.directory / 'inputs'
        self.outputs = self.directory / 'outputs'
        if any(path.is_symlink() or not path.is_dir() for path in (self.inputs, self.outputs)):
            raise ValueError('workspace input/output directories must be regular directories')

    def input_file(self, reference: str) -> Path:
        parts = PurePosixPath(reference).parts
        if len(parts) != 2 or parts[0] != 'inputs' or not _SAFE_NAME.fullmatch(parts[1]):
            raise ValueError('input reference must name a file directly under inputs')
        candidate = self.inputs / parts[1]
        if candidate.is_symlink() or not candidate.is_file():
            raise ValueError('input reference is not a regular file in the workspace')
        return candidate

    def write_output(self, name: str, writer: Callable[[BinaryIO], object]) -> str:
        if not _SAFE_NAME.fullmatch(name) or name.startswith('.') or name.endswith('.pending'):
            raise ValueError('output name must be a simple file name')
        destination = self.outputs / name
        if destination.is_symlink() or os.path.lexists(destination):
            raise FileExistsError(destination)

        descriptor, temporary_name = tempfile.mkstemp(prefix='.pending-', suffix='.pending', dir=self.outputs)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                writer(stream)
                stream.flush()
                os.fsync(stream.fileno())
            if temporary.is_symlink() or not temporary.is_file():
                raise OSError('temporary output is not a regular file')
            # The temporary file and final path share outputs/, so readers see
            # either no result or the completely written result.
            os.replace(temporary, destination)
            return f'outputs/{name}'
        except BaseException:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def verify_output_references(self, references: list[str] | tuple[str, ...]) -> tuple[str, ...]:
        verified = []
        for reference in references:
            parts = PurePosixPath(reference).parts
            if (
                len(parts) != 2
                or parts[0] != 'outputs'
                or not _SAFE_NAME.fullmatch(parts[1])
                or parts[1].endswith('.pending')
            ):
                raise ValueError('output reference must name a file directly under outputs')
            candidate = self.outputs / parts[1]
            if candidate.is_symlink() or not candidate.is_file():
                raise ValueError('output reference is not a regular file in the workspace')
            verified.append(f'outputs/{parts[1]}')
        if len(set(verified)) != len(verified):
            raise ValueError('output references must be unique')
        return tuple(verified)
