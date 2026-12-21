import errno
import fnmatch
import json
import mimetypes
import os
import stat
from collections import deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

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
    ) -> None:
        if max_file_size < 1:
            raise ValueError("max_file_size must be positive.")
        self.root = root
        self.exclusions = exclusions if exclusions is not None else configured_exclusions()
        self.max_file_size = max_file_size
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
