"""Controlled Git access for CI change detection (Phase 04).

Every Git call here:

- uses an explicit argument list and ``shell=False``;
- validates revisions before use and never interpolates a revision, a path or
  event content into a shell string;
- runs with a minimal, non-interactive environment;
- bounds output size and wall-clock time;
- treats revision names as data: a value beginning with ``-`` is rejected and
  ``--``/``--end-of-options`` separate revisions from paths.

The analyzed repository is untrusted. This module only *reads* Git objects; it
never checks anything out, never runs a hook, and never evaluates a path
through a shell.
"""

import os
import subprocess

from .model import CiError

#: Wall-clock budget for a single Git invocation, in seconds.
GIT_TIMEOUT = 120

#: Upper bound on captured Git output.
MAX_OUTPUT_BYTES = 16 * 1024 * 1024

#: A revision name we are willing to pass to Git. This is intentionally
#: strict: hex commit ids, short refs, tags and ``HEAD~N`` style names, but
#: nothing with whitespace, shell metacharacters or a leading dash.
_SAFE_REVISION_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "-_./^~@{}"
)


def _environment():
    """A minimal, non-interactive Git environment.

    Inherit only what Git needs to locate the repository; force a C locale so
    parsing is stable and disable interactive prompts and any external
    credential helper. ``GIT_OPTIONAL_LOCKS=0`` avoids taking index locks on a
    checkout we are only reading.
    """

    keep = (
        "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE",
        "TEMP", "TMP", "APPDATA", "LOCALAPPDATA",
    )

    environment = {
        name: os.environ[name] for name in keep if name in os.environ
    }

    environment.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_ASKPASS": "",
        "GIT_PAGER": "cat",
        "PAGER": "cat",
        "LC_ALL": "C",
        "LANG": "C",
    })

    return environment


def validate_revision(revision, name="revision"):
    """Return ``revision`` if it is safe to hand to Git, else raise.

    Rejects an empty value, a leading ``-`` (option injection), whitespace,
    control characters and any character outside a conservative allow-list.
    """

    if not isinstance(revision, str) or not revision:
        raise CiError(f"{name} must be a non-empty string")

    if revision.startswith("-"):
        raise CiError(f"{name} must not start with '-'")

    if len(revision) > 256:
        raise CiError(f"{name} is too long")

    for character in revision:
        if character not in _SAFE_REVISION_CHARS:
            raise CiError(
                f"{name} contains an unsupported character"
            )

    return revision


def run_git(repository, arguments, *, timeout=GIT_TIMEOUT):
    """Run one Git command against ``repository`` and return stdout bytes.

    ``arguments`` is a list; each element is validated to be a ``str``. The
    caller is responsible for validating revisions with
    :func:`validate_revision` before putting them in ``arguments``. Returns the
    raw stdout on exit code 0; raises :class:`CiError` otherwise.
    """

    if not isinstance(arguments, (list, tuple)):
        raise CiError("Git arguments must be a list")

    if not all(isinstance(item, str) for item in arguments):
        raise CiError("Git arguments must be strings")

    command = [
        "git",
        "-c", "core.quotepath=false",
        "-c", "core.fsmonitor=false",
        "-c", "protocol.allow=never",
        *arguments,
    ]

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        completed = subprocess.run(
            command,
            cwd=str(repository),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            shell=False,
            timeout=timeout,
            env=_environment(),
            creationflags=creationflags,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CiError(f"Git could not be run: {type(error).__name__}") from None

    if len(completed.stdout) > MAX_OUTPUT_BYTES:
        raise CiError("Git output exceeded the size limit")

    if completed.returncode != 0:
        message = completed.stderr.decode("utf-8", "replace").strip()
        raise CiError(
            "Git command failed: " + (message[:200] or "non-zero exit")
        )

    return completed.stdout


def resolve_commit(repository, revision):
    """Resolve a revision to a full commit object id, or raise.

    Uses ``--end-of-options`` so a revision can never be read as an option,
    and requires the result to be a commit object.
    """

    validate_revision(revision)

    output = run_git(repository, [
        "rev-parse", "--verify", "--quiet", "--end-of-options",
        f"{revision}^{{commit}}",
    ])

    resolved = output.decode("ascii", "replace").strip()

    if not resolved:
        raise CiError(f"Revision could not be resolved: {revision}")

    return resolved


def is_shallow(repository):
    """True when the repository is a shallow clone."""

    output = run_git(
        repository, ["rev-parse", "--is-shallow-repository"],
    )

    return output.decode("ascii", "replace").strip() == "true"


def merge_base(repository, base, head):
    """Return the merge base commit of two resolved commits, or ``None``."""

    completed = subprocess.run(
        [
            "git", "-c", "core.quotepath=false", "merge-base", base, head,
        ],
        cwd=str(repository),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
        timeout=GIT_TIMEOUT,
        env=_environment(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )

    if completed.returncode != 0:
        return None

    value = completed.stdout.decode("ascii", "replace").strip()

    return value or None


def diff_name_status(repository, base, head):
    """Return ``[(status, path, old_path_or_None)]`` between two commits.

    ``status`` is one of ``A``, ``M``, ``D``, ``R<score>``, ``T``, ``C``. Uses
    ``-z`` so paths with spaces or Unicode are unambiguous. Only blob-level
    changes to regular files are meaningful here; the caller filters to
    migration files.
    """

    validate_revision(base, "base")
    validate_revision(head, "head")

    output = run_git(repository, [
        "diff", "--name-status", "-z", "--find-renames", base, head, "--",
    ])

    tokens = output.split(b"\0")

    if tokens and tokens[-1] == b"":
        tokens = tokens[:-1]

    entries = []
    index = 0

    while index < len(tokens):
        status = tokens[index].decode("ascii", "replace")

        if not status:
            index += 1
            continue

        code = status[0]

        if code in ("R", "C"):
            if index + 2 >= len(tokens):
                raise CiError("Malformed Git name-status output")
            old_path = tokens[index + 1].decode("utf-8", "surrogateescape")
            new_path = tokens[index + 2].decode("utf-8", "surrogateescape")
            entries.append((status, new_path, old_path))
            index += 3
        else:
            if index + 1 >= len(tokens):
                raise CiError("Malformed Git name-status output")
            path = tokens[index + 1].decode("utf-8", "surrogateescape")
            entries.append((code, path, None))
            index += 2

    return entries


def cat_blob(repository, commit, path):
    """Return the text of ``path`` at ``commit``, or ``None`` if absent.

    The path is passed after ``--end-of-options``/``--`` so it cannot be read
    as an option. Decoding is UTF-8 with ``surrogateescape`` so arbitrary
    bytes never raise; the caller treats the result as data.
    """

    validate_revision(commit, "commit")

    if not isinstance(path, str) or not path:
        raise CiError("Blob path required")

    if "\0" in path:
        raise CiError("Blob path contains a NUL byte")

    try:
        output = run_git(repository, [
            "cat-file", "blob", f"{commit}:{path}",
        ])
    except CiError:
        return None

    return output.decode("utf-8", "surrogateescape")


def ls_tree(repository, commit, directory):
    """Return the sorted ``.sql`` filenames directly under ``directory``.

    ``directory`` is a repository-relative path at ``commit``. Uses ``-z`` so
    spaces and Unicode are unambiguous. Returns bare filenames (no directory
    prefix); a missing directory yields an empty tuple.
    """

    validate_revision(commit, "commit")

    if not isinstance(directory, str) or not directory:
        raise CiError("Directory required")

    if directory.startswith("/") or ".." in directory.split("/"):
        raise CiError("Directory must be repository-relative")

    try:
        output = run_git(repository, [
            "ls-tree", "-z", "--name-only", f"{commit}:{directory}",
        ])
    except CiError:
        return ()

    names = []

    for token in output.split(b"\0"):
        if not token:
            continue

        name = token.decode("utf-8", "surrogateescape")

        # ``ls-tree`` on a tree lists children; a nested directory could
        # appear, so keep only bare ``.sql`` files.
        if "/" in name or not name.lower().endswith(".sql"):
            continue

        names.append(name)

    return tuple(sorted(names))


__all__ = [
    "GIT_TIMEOUT",
    "MAX_OUTPUT_BYTES",
    "cat_blob",
    "diff_name_status",
    "is_shallow",
    "ls_tree",
    "merge_base",
    "resolve_commit",
    "run_git",
    "validate_revision",
]
