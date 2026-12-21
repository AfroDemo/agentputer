import errno
import difflib
import fnmatch
import hashlib
import json
import mimetypes
import os
import stat
from collections import deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError


DEFAULT_EXCLUSIONS = (
    ".git",
    ".env",
    ".env.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".ssh",
    ".aws",
    ".azure",
    "node_modules",
    "vendor",
    ".venv",
    "venv",
    "__pycache__",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.keystore",
    "*.p8",
    "*.jks",
    "*.token",
    "*.secret",
    "*.tfstate",
    "id_rsa",
    "id_ed25519",
    "*credential*",
    "*secret*",
)
MAX_DIRECTORY_ENTRIES = 500
MAX_SEARCH_FILES = 5000
MAX_SEARCH_MATCHES = 100
MAX_STRUCTURE_ENTRIES = 1000
MAX_TOOL_RESULT_CHARS = 600_000
MAX_RELATIVE_PATH_CHARS = 4096


class ProjectError(ValueError):
    """A project root could not be selected or accessed."""


class FileToolError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ChangeBatchError(FileToolError):
    def __init__(
        self,
        message: str,
        *,
        failed_path: str | None,
        rolled_back_paths: list[str],
        rollback_failures: list[str],
    ) -> None:
        super().__init__("apply_failed", message)
        self.failed_path = failed_path
        self.rolled_back_paths = rolled_back_paths
        self.rollback_failures = rollback_failures


class _ListDirectoryArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(default="", max_length=MAX_RELATIVE_PATH_CHARS)


class _ReadFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)


class _SearchFilesArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1, max_length=500)
    search_in: str = Field(default="both", pattern="^(both|content|filename)$")
    case_sensitive: bool = True
    extensions: list[str] = Field(default_factory=list, max_length=20)


class _StructureArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_depth: int = Field(default=4, ge=1, le=8)
    include_files: bool = True


class _FileInfoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)


class _CreateFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)
    content: str = Field(max_length=256 * 1024)


class _EditFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)
    content: str = Field(max_length=256 * 1024)


class _ApplyPatchArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)
    old_text: str = Field(min_length=1, max_length=256 * 1024)
    new_text: str = Field(max_length=256 * 1024)


class _DeleteFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=MAX_RELATIVE_PATH_CHARS)


@dataclass(frozen=True)
class DirectoryEntry:
    name: str
    path: str
    kind: str
    extension: str | None
    size_bytes: int
    mime_type: str

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "path": self.path,
            "kind": self.kind,
            "extension": self.extension,
            "size_bytes": self.size_bytes,
            "mime_type": self.mime_type,
        }


def validate_project_root(value: str) -> Path:
    if not value.strip() or len(value) > MAX_RELATIVE_PATH_CHARS or "\x00" in value:
        raise ProjectError("Enter a valid local project directory path.")

    try:
        root = Path(value).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ProjectError("The selected directory does not exist or cannot be accessed.") from exc

    if not root.is_dir():
        raise ProjectError("The selected path is not a directory.")

    try:
        with os.scandir(root) as entries:
            next(entries, None)
    except OSError as exc:
        raise ProjectError("The selected directory is not readable.") from exc
    return root


def configured_exclusions(value: str | None = None) -> tuple[str, ...]:
    configured = os.getenv("PUTER_LAB_EXCLUDE") if value is None else value
    custom: list[str] = []
    if configured:
        for pattern in configured.split(","):
            pattern = pattern.strip()
            candidate = PurePosixPath(pattern)
            if (
                not pattern
                or candidate.is_absolute()
                or "\\" in pattern
                or "\x00" in pattern
                or ".." in candidate.parts
            ):
                raise ValueError(f"Invalid filesystem exclusion pattern: {pattern!r}")
            custom.append(pattern)
    return tuple(dict.fromkeys((*DEFAULT_EXCLUSIONS, *custom)))


def _relative_parts(value: str, *, allow_root: bool) -> tuple[str, ...]:
    if not isinstance(value, str) or len(value) > MAX_RELATIVE_PATH_CHARS or "\x00" in value:
        raise FileToolError("invalid_path", "Path must be a short project-relative path.")
    if value in ("", ".") and allow_root:
        return ()
    if not value or value.startswith("/") or "\\" in value or ":" in value:
        raise FileToolError("invalid_path", "Only project-relative paths are allowed.")
    parts = tuple(value.split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise FileToolError("invalid_path", "Path traversal and empty path segments are not allowed.")
    return parts


class ProjectFilesystem:
    def __init__(
        self,
        root: Path,
        *,
        exclusions: tuple[str, ...] | None = None,
        max_file_size: int = 256 * 1024,
        protected_paths: tuple[Path, ...] = (),
    ) -> None:
        if max_file_size < 1:
            raise ValueError("max_file_size must be positive.")
        self.root = root
        self.exclusions = exclusions if exclusions is not None else configured_exclusions()
        self.max_file_size = max_file_size
        self.protected_paths = tuple(
            protected.resolve(strict=False) for protected in protected_paths
        )
        self._dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        self._file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)

    def _excluded(self, parts: tuple[str, ...]) -> bool:
        for index, part in enumerate(parts):
            relative = "/".join(parts[: index + 1])
            if any(
                fnmatch.fnmatchcase(part.casefold(), pattern.casefold())
                or fnmatch.fnmatchcase(relative.casefold(), pattern.casefold())
                for pattern in self.exclusions
            ):
                return True
        return False

    def _open_directory(self, parts: tuple[str, ...]) -> int:
        if self._excluded(parts):
            raise FileToolError("excluded_path", "The requested path is excluded from project access.")
        try:
            descriptor = os.open(self.root, self._dir_flags)
        except OSError as exc:
            raise FileToolError("project_unavailable", "The selected project is no longer accessible.") from exc

        try:
            for part in parts:
                try:
                    child = os.open(part, self._dir_flags, dir_fd=descriptor)
                except OSError as exc:
                    raise self._path_error(exc, "directory") from exc
                os.close(descriptor)
                descriptor = child
            return descriptor
        except Exception:
            os.close(descriptor)
            raise

    @staticmethod
    def _path_error(exc: OSError, target: str) -> FileToolError:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            return FileToolError("symlink_or_not_directory", "Symbolic links and non-directory path segments are not accessible.")
        if exc.errno == errno.ENOENT:
            return FileToolError("not_found", f"The requested {target} does not exist.")
        if exc.errno in (errno.EACCES, errno.EPERM):
            return FileToolError("permission_denied", f"The requested {target} is not readable.")
        return FileToolError("filesystem_error", f"The requested {target} could not be accessed.")

    def _open_file(self, parts: tuple[str, ...]) -> tuple[int, os.stat_result]:
        if not parts:
            raise FileToolError("invalid_path", "A file path is required.")
        if self._excluded(parts):
            raise FileToolError("excluded_path", "The requested path is excluded from project access.")
        parent = self._open_directory(parts[:-1])
        descriptor = -1
        try:
            try:
                descriptor = os.open(parts[-1], self._file_flags, dir_fd=parent)
                metadata = os.fstat(descriptor)
            except OSError as exc:
                raise self._path_error(exc, "file") from exc
            if not stat.S_ISREG(metadata.st_mode):
                raise FileToolError("not_a_file", "The requested path is not a regular file.")
            if metadata.st_size > self.max_file_size:
                raise FileToolError(
                    "file_too_large",
                    f"File exceeds the {self.max_file_size}-byte read limit.",
                )
            return descriptor, metadata
        except Exception:
            if descriptor >= 0:
                os.close(descriptor)
            raise
        finally:
            os.close(parent)

    @staticmethod
    def _file_type(name: str) -> tuple[str | None, str]:
        extension = Path(name).suffix.lower() or None
        mime_type = mimetypes.guess_type(name, strict=False)[0] or "application/octet-stream"
        return extension, mime_type

    def list_directory(self, path: str = "", *, limit: int = MAX_DIRECTORY_ENTRIES) -> dict[str, object]:
        parts = _relative_parts(path, allow_root=True)
        descriptor = self._open_directory(parts)
        entries: list[DirectoryEntry] = []
        truncated = False
        try:
            with os.scandir(descriptor) as iterator:
                for entry in iterator:
                    if entry.is_symlink():
                        continue
                    relative_parts = (*parts, entry.name)
                    if self._excluded(relative_parts):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        kind = "directory"
                    elif entry.is_file(follow_symlinks=False):
                        kind = "file"
                    else:
                        continue
                    metadata = entry.stat(follow_symlinks=False)
                    extension, mime_type = self._file_type(entry.name)
                    if len(entries) >= limit:
                        truncated = True
                        break
                    entries.append(
                        DirectoryEntry(
                            name=entry.name,
                            path="/".join(relative_parts),
                            kind=kind,
                            extension=extension,
                            size_bytes=metadata.st_size,
                            mime_type=mime_type,
                        )
                    )
        except OSError as exc:
            raise FileToolError("directory_unreadable", "The requested directory could not be listed.") from exc
        finally:
            os.close(descriptor)
        entries.sort(key=lambda item: (item.kind != "directory", item.name.casefold()))
        return {
            "path": "/".join(parts),
            "entries": [entry.as_dict() for entry in entries],
            "truncated": truncated,
        }

    def read_file(
        self,
        path: str,
        *,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> dict[str, object]:
        parts = _relative_parts(path, allow_root=False)
        if start_line is not None and start_line < 1:
            raise FileToolError("invalid_line_range", "start_line must be at least 1.")
        if end_line is not None and end_line < 1:
            raise FileToolError("invalid_line_range", "end_line must be at least 1.")
        if start_line is not None and end_line is not None and end_line < start_line:
            raise FileToolError("invalid_line_range", "end_line must not be before start_line.")

        descriptor, metadata = self._open_file(parts)
        try:
            with os.fdopen(descriptor, "rb") as source:
                data = source.read(self.max_file_size + 1)
        except OSError as exc:
            raise FileToolError("file_unreadable", "The requested file could not be read.") from exc
        if len(data) > self.max_file_size:
            raise FileToolError("file_too_large", f"File exceeds the {self.max_file_size}-byte read limit.")
        if b"\x00" in data:
            raise FileToolError("binary_file", "Binary files cannot be previewed or read by the agent.")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileToolError("binary_file", "Only valid UTF-8 text files can be read.") from exc

        lines = text.splitlines()
        first = start_line or 1
        last = min(end_line or len(lines), len(lines))
        selected_lines = lines[first - 1 : last] if first <= len(lines) else []
        selected_text = text if start_line is None and end_line is None else "\n".join(selected_lines)
        extension, mime_type = self._file_type(parts[-1])
        return {
            "path": "/".join(parts),
            "extension": extension,
            "mime_type": mime_type,
            "size_bytes": metadata.st_size,
            "line_start": first,
            "line_end": first + len(selected_lines) - 1 if selected_lines else first - 1,
            "content": selected_text,
        }

    def get_file_info(self, path: str) -> dict[str, object]:
        parts = _relative_parts(path, allow_root=False)
        descriptor, metadata = self._open_file(parts)
        os.close(descriptor)
        extension, mime_type = self._file_type(parts[-1])
        return {
            "path": "/".join(parts),
            "name": parts[-1],
            "kind": "file",
            "extension": extension,
            "size_bytes": metadata.st_size,
            "mime_type": mime_type,
        }

    def search_files(
        self,
        query: str,
        *,
        search_in: str = "both",
        case_sensitive: bool = True,
        extensions: list[str] | None = None,
    ) -> dict[str, object]:
        arguments = _SearchFilesArguments.model_validate(
            {
                "query": query,
                "search_in": search_in,
                "case_sensitive": case_sensitive,
                "extensions": extensions or [],
            }
        )
        normalized_extensions = {
            extension.lower() if extension.startswith(".") else f".{extension.lower()}"
            for extension in arguments.extensions
        }
        needle = arguments.query if arguments.case_sensitive else arguments.query.casefold()
        queue: deque[str] = deque([""])
        matches: list[dict[str, object]] = []
        scanned_files = 0
        visited_entries = 0
        skipped_files = 0
        truncated = False

        while queue and visited_entries < MAX_SEARCH_FILES and len(matches) < MAX_SEARCH_MATCHES:
            directory = queue.popleft()
            remaining = MAX_SEARCH_FILES - visited_entries
            listing = self.list_directory(directory, limit=remaining)
            if listing["truncated"]:
                truncated = True
            for entry in listing["entries"]:
                visited_entries += 1
                relative = str(entry["path"])
                if entry["kind"] == "directory":
                    queue.append(relative)
                    continue
                extension = entry["extension"]
                if normalized_extensions and extension not in normalized_extensions:
                    continue

                if arguments.search_in in ("both", "filename"):
                    candidate = relative if arguments.case_sensitive else relative.casefold()
                    if needle in candidate:
                        matches.append(
                            {"path": relative, "match_type": "filename", "line": None, "snippet": None}
                        )
                        if len(matches) >= MAX_SEARCH_MATCHES:
                            truncated = True
                            break

                if arguments.search_in not in ("both", "content"):
                    continue
                scanned_files += 1
                try:
                    file_data = self.read_file(relative)
                except FileToolError as exc:
                    if exc.code in ("binary_file", "file_too_large", "permission_denied", "not_found"):
                        skipped_files += 1
                        continue
                    raise

                for line_number, line in enumerate(str(file_data["content"]).splitlines(), 1):
                    candidate = line if arguments.case_sensitive else line.casefold()
                    if needle not in candidate:
                        continue
                    matches.append(
                        {
                            "path": relative,
                            "match_type": "content",
                            "line": line_number,
                            "snippet": line[:240],
                        }
                    )
                    if len(matches) >= MAX_SEARCH_MATCHES:
                        truncated = True
                        break
                if len(matches) >= MAX_SEARCH_MATCHES:
                    break

        if queue or visited_entries >= MAX_SEARCH_FILES:
            truncated = True
        return {
            "query": arguments.query,
            "search_in": arguments.search_in,
            "case_sensitive": arguments.case_sensitive,
            "extensions": sorted(normalized_extensions),
            "matches": matches,
            "scanned_files": scanned_files,
            "skipped_files": skipped_files,
            "truncated": truncated,
        }

    def get_project_structure(
        self,
        *,
        max_depth: int = 4,
        include_files: bool = True,
    ) -> dict[str, object]:
        arguments = _StructureArguments.model_validate(
            {"max_depth": max_depth, "include_files": include_files}
        )
        queue: deque[tuple[str, int]] = deque([("", 0)])
        entries: list[dict[str, object]] = []
        truncated = False
        while queue and len(entries) < MAX_STRUCTURE_ENTRIES:
            directory, depth = queue.popleft()
            listing = self.list_directory(directory)
            if listing["truncated"]:
                truncated = True
            for entry in listing["entries"]:
                if entry["kind"] == "directory":
                    entries.append({"path": entry["path"], "kind": "directory"})
                    if depth + 1 < arguments.max_depth:
                        queue.append((str(entry["path"]), depth + 1))
                elif arguments.include_files:
                    entries.append(
                        {
                            "path": entry["path"],
                            "kind": "file",
                            "size_bytes": entry["size_bytes"],
                            "extension": entry["extension"],
                        }
                    )
                if len(entries) >= MAX_STRUCTURE_ENTRIES:
                    truncated = True
                    break
        if queue:
            truncated = True
        return {"entries": entries, "truncated": truncated}

    def _writable_parts(self, path: str) -> tuple[str, ...]:
        parts = _relative_parts(path, allow_root=False)
        if self._excluded(parts):
            raise FileToolError("excluded_path", "The requested path is protected from project changes.")
        target = self.root.joinpath(*parts).resolve(strict=False)
        if any(target == protected or protected in target.parents for protected in self.protected_paths):
            raise FileToolError("protected_path", "The requested path belongs to application-managed data.")
        return parts

    @staticmethod
    def _decode_edit_content(data: bytes, path: str) -> str:
        if b"\x00" in data:
            raise FileToolError("binary_file", f"{path} is binary and cannot be changed.")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileToolError("invalid_encoding", f"{path} is not valid UTF-8 text.") from exc

    def _read_change_target(self, parts: tuple[str, ...]) -> tuple[str, str, int, int]:
        descriptor, metadata = self._open_file(parts)
        try:
            with os.fdopen(descriptor, "rb") as source:
                data = source.read(self.max_file_size + 1)
        except OSError as exc:
            raise FileToolError("file_unreadable", "The requested file could not be read.") from exc
        if len(data) > self.max_file_size:
            raise FileToolError(
                "file_too_large",
                f"File exceeds the {self.max_file_size}-byte change limit.",
            )
        content = self._decode_edit_content(data, "/".join(parts))
        return (
            content,
            hashlib.sha256(data).hexdigest(),
            stat.S_IMODE(metadata.st_mode),
            metadata.st_mtime_ns,
        )

    def _open_parent(self, parts: tuple[str, ...], *, create_missing: bool) -> tuple[int, list[str]]:
        descriptor = os.open(self.root, self._dir_flags)
        created_directories: list[str] = []
        traversed: list[str] = []
        try:
            for part in parts[:-1]:
                traversed.append(part)
                try:
                    child = os.open(part, self._dir_flags, dir_fd=descriptor)
                except FileNotFoundError:
                    if not create_missing:
                        raise FileToolError("not_found", "The requested parent directory does not exist.")
                    try:
                        os.mkdir(part, mode=0o755, dir_fd=descriptor)
                        created_directories.append("/".join(traversed))
                    except FileExistsError:
                        pass
                    except OSError as exc:
                        raise FileToolError("directory_create_failed", "A parent directory could not be created.") from exc
                    try:
                        child = os.open(part, self._dir_flags, dir_fd=descriptor)
                    except OSError as exc:
                        raise self._path_error(exc, "parent directory") from exc
                except OSError as exc:
                    raise self._path_error(exc, "parent directory") from exc
                os.close(descriptor)
                descriptor = child
            return descriptor, created_directories
        except Exception:
            os.close(descriptor)
            self._remove_created_directories(created_directories)
            raise

    def _remove_created_directories(self, directories: list[str]) -> list[str]:
        failures: list[str] = []
        for directory in reversed(directories):
            parts = _relative_parts(directory, allow_root=False)
            parent_parts = parts[:-1]
            try:
                parent = self._open_directory(parent_parts)
                try:
                    os.rmdir(parts[-1], dir_fd=parent)
                finally:
                    os.close(parent)
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    failures.append(directory)
            except FileToolError as exc:
                if exc.code != "not_found":
                    failures.append(directory)
        return failures

    def _assert_target_absent(self, parts: tuple[str, ...]) -> None:
        try:
            parent = self._open_directory(parts[:-1])
        except FileToolError as exc:
            if exc.code == "not_found":
                return
            raise
        try:
            try:
                os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise FileToolError("already_exists", "A file already exists at the requested path.")
        finally:
            os.close(parent)

    def _validate_creation_parent(self, parts: tuple[str, ...]) -> None:
        try:
            descriptor, _ = self._open_parent(parts, create_missing=False)
        except FileToolError as exc:
            if exc.code == "not_found":
                return
            raise
        try:
            try:
                os.stat(parts[-1], dir_fd=descriptor, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise FileToolError("already_exists", "A file already exists at the requested path.")
        finally:
            os.close(descriptor)

    def propose_change(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        schemas: dict[str, type[BaseModel]] = {
            "create_file": _CreateFileArguments,
            "edit_file": _EditFileArguments,
            "apply_patch": _ApplyPatchArguments,
            "delete_file": _DeleteFileArguments,
        }
        schema = schemas.get(name)
        if schema is None:
            raise FileToolError("unknown_tool", f"Unknown change proposal tool: {name}")
        try:
            parsed = schema.model_validate(arguments)
        except ValidationError as exc:
            raise FileToolError("invalid_arguments", f"Invalid arguments for {name}.") from exc

        parts = self._writable_parts(parsed.path)
        original_content: str | None = None
        original_hash: str | None = None
        original_mode: int | None = None
        original_mtime_ns: int | None = None

        if name == "create_file":
            content = parsed.content
            self._validate_creation_parent(parts)
        else:
            original_content, original_hash, original_mode, original_mtime_ns = self._read_change_target(parts)
            if name == "edit_file":
                content = parsed.content
            elif name == "apply_patch":
                occurrences = original_content.count(parsed.old_text)
                if occurrences != 1:
                    raise FileToolError(
                        "patch_context",
                        "The patch context must match exactly once in the current file.",
                    )
                content = original_content.replace(parsed.old_text, parsed.new_text, 1)
            else:
                content = None

        if content is not None:
            try:
                proposed_bytes = content.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise FileToolError("invalid_encoding", "Proposed content must be valid UTF-8 text.") from exc
            if b"\x00" in proposed_bytes:
                raise FileToolError("binary_file", "Proposed content cannot contain binary NUL bytes.")
            if len(proposed_bytes) > self.max_file_size:
                raise FileToolError(
                    "file_too_large",
                    f"Proposed content exceeds the {self.max_file_size}-byte change limit.",
                )
            if content == original_content:
                raise FileToolError("no_changes", "The proposed content does not change the file.")
            proposed_hash = hashlib.sha256(proposed_bytes).hexdigest()
        else:
            proposed_bytes = b""
            proposed_hash = None

        path = "/".join(parts)
        old_text = original_content or ""
        new_text = content or ""
        before = old_text.splitlines(keepends=True)
        after = new_text.splitlines(keepends=True)
        diff_lines = list(
            difflib.unified_diff(
                before,
                after,
                fromfile=f"a/{path}" if original_content is not None else "/dev/null",
                tofile=f"b/{path}" if content is not None else "/dev/null",
            )
        )
        diff = "".join(diff_lines)
        return {
            "operation": name,
            "path": path,
            "absolute_path": str(self.root.joinpath(*parts)),
            "status": "proposed",
            "validation_error": None,
            "original_content": original_content,
            "proposed_content": content,
            "original_hash": original_hash,
            "proposed_hash": proposed_hash,
            "original_mode": original_mode,
            "original_mtime_ns": original_mtime_ns,
            "applied_hash": None,
            "created_directories": [],
            "diff": diff,
            "added_lines": sum(line.startswith("+") and not line.startswith("+++") for line in diff_lines),
            "removed_lines": sum(line.startswith("-") and not line.startswith("---") for line in diff_lines),
        }

    def _verify_proposal_current(self, operation: dict[str, Any]) -> None:
        parts = self._writable_parts(str(operation["path"]))
        if operation["operation"] == "create_file":
            self._assert_target_absent(parts)
            return
        _, current_hash, _, _ = self._read_change_target(parts)
        if current_hash != operation["original_hash"]:
            raise FileToolError(
                "stale_change",
                f"{operation['path']} changed since the proposal was generated. Generate a new proposal.",
            )

    def _write_atomic(
        self,
        parts: tuple[str, ...],
        content: str,
        *,
        mode: int | None,
        mtime_ns: int | None = None,
        create_only: bool = False,
    ) -> list[str]:
        data = content.encode("utf-8")
        parent, created_directories = self._open_parent(parts, create_missing=True)
        temporary = f".puter-lab-{uuid4().hex}.tmp"
        descriptor = -1
        try:
            descriptor = os.open(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                mode if mode is not None else 0o666,
                dir_fd=parent,
            )
            with os.fdopen(descriptor, "wb", closefd=True) as destination:
                descriptor = -1
                destination.write(data)
                destination.flush()
                os.fsync(destination.fileno())
                if mode is not None:
                    os.fchmod(destination.fileno(), mode)
            if create_only:
                os.link(
                    temporary,
                    parts[-1],
                    src_dir_fd=parent,
                    dst_dir_fd=parent,
                    follow_symlinks=False,
                )
                os.unlink(temporary, dir_fd=parent)
            else:
                os.replace(
                    temporary,
                    parts[-1],
                    src_dir_fd=parent,
                    dst_dir_fd=parent,
                )
            if mtime_ns is not None:
                os.utime(
                    parts[-1],
                    ns=(mtime_ns, mtime_ns),
                    dir_fd=parent,
                    follow_symlinks=False,
                )
            os.fsync(parent)
            return created_directories
        except FileExistsError as exc:
            self._remove_created_directories(created_directories)
            raise FileToolError("already_exists", "A file already exists at the requested path.") from exc
        except OSError as exc:
            self._remove_created_directories(created_directories)
            raise FileToolError("apply_failed", "The file could not be written atomically.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            try:
                os.unlink(temporary, dir_fd=parent)
            except FileNotFoundError:
                pass
            finally:
                os.close(parent)

    def _unlink_if_hash_matches(self, parts: tuple[str, ...], expected_hash: str) -> None:
        parent = self._open_directory(parts[:-1])
        descriptor = -1
        try:
            try:
                descriptor = os.open(parts[-1], self._file_flags, dir_fd=parent)
                metadata = os.fstat(descriptor)
            except OSError as exc:
                raise self._path_error(exc, "file") from exc
            if not stat.S_ISREG(metadata.st_mode):
                raise FileToolError("not_a_file", "Only regular files can be deleted.")
            with os.fdopen(descriptor, "rb", closefd=True) as source:
                descriptor = -1
                data = source.read(self.max_file_size + 1)
            if hashlib.sha256(data).hexdigest() != expected_hash:
                raise FileToolError("stale_change", "The file changed before the operation could be applied.")
            current = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            if (current.st_dev, current.st_ino) != (metadata.st_dev, metadata.st_ino):
                raise FileToolError("stale_change", "The file changed before the operation could be applied.")
            os.unlink(parts[-1], dir_fd=parent)
            os.fsync(parent)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            os.close(parent)

    def _apply_change(self, operation: dict[str, Any]) -> dict[str, Any]:
        parts = self._writable_parts(str(operation["path"]))
        self._verify_proposal_current(operation)
        name = operation["operation"]
        if name == "delete_file":
            self._unlink_if_hash_matches(parts, str(operation["original_hash"]))
            operation["applied_hash"] = None
            operation["created_directories"] = []
        else:
            content = operation["proposed_content"]
            if not isinstance(content, str):
                raise FileToolError("invalid_proposal", "The proposed file content is unavailable.")
            created_directories = self._write_atomic(
                parts,
                content,
                mode=operation.get("original_mode"),
                create_only=name == "create_file",
            )
            operation["applied_hash"] = operation["proposed_hash"]
            operation["created_directories"] = created_directories
        operation["status"] = "applied"
        return operation

    def _current_hash_or_none(self, parts: tuple[str, ...]) -> str | None:
        try:
            _, file_hash, _, _ = self._read_change_target(parts)
            return file_hash
        except FileToolError as exc:
            if exc.code == "not_found":
                return None
            raise

    def proposal_is_applied(self, operation: dict[str, Any]) -> bool:
        parts = self._writable_parts(str(operation["path"]))
        current_hash = self._current_hash_or_none(parts)
        if operation["operation"] == "delete_file":
            return False
        return current_hash is not None and current_hash == operation.get("proposed_hash")

    def _restore_original(self, operation: dict[str, Any]) -> None:
        content = operation.get("original_content")
        if not isinstance(content, str):
            raise FileToolError("undo_unavailable", "The original file content is unavailable for restoration.")
        self._write_atomic(
            self._writable_parts(str(operation["path"])),
            content,
            mode=operation.get("original_mode"),
            mtime_ns=operation.get("original_mtime_ns"),
        )

    def _rollback_change(self, operation: dict[str, Any]) -> None:
        parts = self._writable_parts(str(operation["path"]))
        current_hash = self._current_hash_or_none(parts)
        if operation["operation"] == "create_file":
            if current_hash is None:
                return
            if current_hash != operation.get("proposed_hash"):
                raise FileToolError("rollback_conflict", f"{operation['path']} changed during rollback.")
            self._unlink_if_hash_matches(parts, str(operation["proposed_hash"]))
            self._remove_created_directories(operation.get("created_directories", []))
            return
        if operation["operation"] == "delete_file":
            if current_hash is None:
                self._restore_original(operation)
            elif current_hash != operation.get("original_hash"):
                raise FileToolError("rollback_conflict", f"{operation['path']} changed during rollback.")
            return
        if current_hash == operation.get("original_hash"):
            return
        if current_hash != operation.get("proposed_hash"):
            raise FileToolError("rollback_conflict", f"{operation['path']} changed during rollback.")
        self._restore_original(operation)

    def apply_changes(self, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not operations:
            raise FileToolError("invalid_proposal", "At least one valid operation is required.")
        for operation in operations:
            if operation.get("status") not in {"proposed", "approved"} or operation.get("validation_error"):
                raise FileToolError("invalid_proposal", "Every operation must pass validation before approval.")
        for operation in operations:
            self._verify_proposal_current(operation)

        applied: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        try:
            for operation in operations:
                current = operation
                applied.append(self._apply_change(operation))
                current = None
        except Exception as exc:
            rollback_failures: list[str] = []
            rolled_back_paths: list[str] = []
            rollback_candidates = ([current] if current is not None else []) + list(reversed(applied))
            for operation in rollback_candidates:
                if operation is None:
                    continue
                try:
                    self._rollback_change(operation)
                    rolled_back_paths.append(str(operation["path"]))
                except (FileToolError, OSError) as rollback_error:
                    rollback_failures.append(f"{operation['path']}: {rollback_error}")
            detail = "The change batch failed; applied operations were rolled back."
            if rollback_failures:
                detail += f" Rollback failures: {'; '.join(rollback_failures)}"
            if isinstance(exc, FileToolError):
                detail += f" Cause: {exc}"
            else:
                detail += " Cause: an unexpected filesystem error."
            raise ChangeBatchError(
                detail,
                failed_path=str(current["path"]) if current is not None else None,
                rolled_back_paths=rolled_back_paths,
                rollback_failures=rollback_failures,
            ) from exc
        return applied

    def undo_change(self, operation: dict[str, Any]) -> dict[str, Any]:
        if operation.get("status") != "applied":
            raise FileToolError("not_applied", "Only successfully applied operations can be undone.")
        parts = self._writable_parts(str(operation["path"]))
        current_hash = self._current_hash_or_none(parts)
        if operation["operation"] == "delete_file":
            if current_hash is not None:
                raise FileToolError("undo_conflict", "A file now exists at the deleted path; undo was refused.")
            self._restore_original(operation)
        elif current_hash != operation.get("proposed_hash"):
            raise FileToolError(
                "undo_conflict",
                "The file changed after this operation was applied; undo was refused.",
            )
        elif operation["operation"] == "create_file":
            self._unlink_if_hash_matches(parts, str(operation["proposed_hash"]))
            self._remove_created_directories(operation.get("created_directories", []))
        else:
            self._restore_original(operation)
        operation["status"] = "rolled_back"
        return operation

    def execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, object]:
        try:
            if name == "list_directory":
                args = _ListDirectoryArguments.model_validate(arguments)
                result = self.list_directory(args.path)
            elif name == "read_file":
                args = _ReadFileArguments.model_validate(arguments)
                result = self.read_file(args.path, start_line=args.start_line, end_line=args.end_line)
            elif name == "search_files":
                args = _SearchFilesArguments.model_validate(arguments)
                result = self.search_files(
                    args.query,
                    search_in=args.search_in,
                    case_sensitive=args.case_sensitive,
                    extensions=args.extensions,
                )
            elif name == "get_project_structure":
                args = _StructureArguments.model_validate(arguments)
                result = self.get_project_structure(
                    max_depth=args.max_depth,
                    include_files=args.include_files,
                )
            elif name == "get_file_info":
                args = _FileInfoArguments.model_validate(arguments)
                result = self.get_file_info(args.path)
            else:
                raise FileToolError("unknown_tool", f"Unknown filesystem tool: {name}")
        except ValidationError as exc:
            raise FileToolError("invalid_arguments", f"Invalid arguments for {name}.") from exc

        if len(json.dumps(result, ensure_ascii=False)) > MAX_TOOL_RESULT_CHARS:
            raise FileToolError("result_too_large", "Tool result exceeded the response-size limit.")
        return result
