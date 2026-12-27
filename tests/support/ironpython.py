"""Host pyRevit's IronPython 2.7.12 engine without starting Revit."""

from __future__ import annotations

import base64
import codecs
import ctypes
from ctypes import wintypes
import functools
import hashlib
import locale
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

NETFX = "netfx"
NETCORE = "netcore"
RESULT_MARKER = "FORMWORK-IRONPYTHON-RESULT:"
INSTALL_OVERRIDE = "FORMWORK_PYREVIT_ROOT"
ENGINE_ASSEMBLIES = (
    "pyRevitLabs.IronPython.dll",
    "pyRevitLabs.IronPython.Modules.dll",
)
HOST_DIR = Path(__file__).with_name("ironpython_netcore_host")
HOST_NAME = "FormworkIronPythonHost"
HOST_PROJECT = HOST_NAME + ".csproj"
HOST_ASSEMBLY = HOST_NAME + ".dll"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def program_files() -> tuple[Path, ...]:
    return tuple(dict.fromkeys(Path(os.environ[key]) for key in ("ProgramW6432", "ProgramFiles") if key in os.environ))


def engine_dir(runtime: str) -> Path | None:
    """Find the engine; an explicit install root replaces all default locations."""
    if runtime not in (NETFX, NETCORE):
        raise ValueError("Unknown IronPython runtime: " + runtime)
    override = os.environ.get(INSTALL_OVERRIDE)
    roots = [Path(override)] if override else [
        *(path / "pyRevit-Master" for path in program_files()),
        Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "pyRevit-Master",
    ]
    for root in roots:
        engine = root / "bin" / runtime / "engines" / "IPY2712PR"
        if (engine / "pyRevitLoader.dll").is_file():
            return engine.resolve()
    return None


def _console_output() -> dict[str, str]:
    # CREATE_NO_WINDOW uses the OEM code page, not Python's locale (or UTF-8 mode).
    if os.name == "nt":
        try:
            encoding = "cp%d" % ctypes.windll.kernel32.GetOEMCP()
            codecs.lookup(encoding)
            return {"encoding": encoding, "errors": "replace"}
        except (AttributeError, LookupError, OSError):
            pass
    return {"encoding": locale.getpreferredencoding(False), "errors": "replace"}


def _powershell() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def _dotnet() -> Path | None:
    # pyRevit's engine and WebView2 loader are x64. Prefer the system's x64 host.
    for root in program_files():
        candidate = root / "dotnet" / "dotnet.exe"
        if candidate.is_file():
            return candidate
    found = shutil.which("dotnet")
    return Path(found) if found else None


@functools.lru_cache(maxsize=None)
def _desktop_runtimes(dotnet: Path) -> set[str]:
    output = subprocess.run(
        [str(dotnet), "--list-runtimes"], capture_output=True, check=True,
        timeout=15, creationflags=NO_WINDOW, **_console_output(),
    ).stdout
    versions = [line.split() for line in output.splitlines()]
    return {parts[0] for parts in versions if len(parts) >= 2 and parts[1].startswith("10.")}


def _framework_installed() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full") as key:
            release, _ = winreg.QueryValueEx(key, "Release")
        return release >= 528040  # .NET Framework 4.8 or later
    except FileNotFoundError:
        return False


def engine_available(runtime: str) -> tuple[bool, str]:
    """Return (available, reason) without raising or building anything."""
    try:
        if os.name != "nt":
            return False, "The pyRevit IronPython engines require Windows"
        engine = engine_dir(runtime)
        if engine is None:
            return False, f"pyRevit {runtime} IPY2712PR engine not found (install root override: {INSTALL_OVERRIDE})"
        assemblies = ENGINE_ASSEMBLIES
        if runtime == NETCORE:
            assemblies += ("pyRevitLabs.Microsoft.Scripting.dll",)
        for name in assemblies:
            if not (engine / name).is_file():
                return False, f"Missing pyRevit {runtime} engine assembly: {name}"
        if runtime == NETFX:
            if not _framework_installed():
                return False, ".NET Framework 4.8 or later is not installed"
            if not _powershell().is_file():
                return False, "Windows PowerShell 5.1 was not found"
        else:
            dotnet = _dotnet()
            if dotnet is None:
                return False, ".NET host not found in Program Files or on PATH"
            missing = {"Microsoft.NETCore.App", "Microsoft.WindowsDesktop.App"} - _desktop_runtimes(dotnet)
            if missing:
                return False, f".NET 10 runtime not found: {', '.join(sorted(missing))}"
        return True, ""
    except Exception as exc:  # Availability checks return diagnostics, not exceptions.
        return False, f"{type(exc).__name__}: {exc}"


def _build_host(dotnet: Path, engine: Path) -> Path:
    cache = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "formwork" / "ironpython_netcore_host"
    # The source and engine reference paths are build inputs.
    digest = hashlib.sha256(str(engine).encode("utf-8"))
    sources = ("Program.cs", HOST_PROJECT)
    for name in sources:
        digest.update((HOST_DIR / name).read_bytes())
    final = cache / digest.hexdigest()[:16]
    host = final / "out" / HOST_ASSEMBLY
    if host.is_file():
        return host

    cache.mkdir(parents=True, exist_ok=True)
    # Build in staging so concurrent runs never see a half-built host.
    with tempfile.TemporaryDirectory(prefix="build-", dir=cache) as temp:
        staging = Path(temp) / "host"
        staging.mkdir()
        for name in sources:
            shutil.copy2(HOST_DIR / name, staging / name)
        completed = subprocess.run(
            [
                str(dotnet), "build", str(staging / HOST_PROJECT),
                "-c", "Release", "-o", str(staging / "out"),
                # One in-process node and no build servers.
                "-nologo", "-m:1", "-nodeReuse:false", "--disable-build-servers",
                "-p:UseSharedCompilation=false", f"-p:PyRevitEngineDir={engine}",
            ],
            capture_output=True, timeout=90, creationflags=NO_WINDOW, **_console_output(),
            env=dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1"),
        )
        if completed.returncode or not (staging / "out" / HOST_ASSEMBLY).is_file():
            raise RuntimeError(
                "Could not build the IronPython host (requires the .NET 10 SDK):\n"
                + completed.stdout + completed.stderr
            )
        try:
            staging.rename(final)
        except OSError:
            if not host.is_file():
                raise
    return host


# A Windows job with kill-on-close owns both the engine and its WebView2 children.
class _BasicJobLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t),
        ("active_process_limit", wintypes.DWORD), ("affinity", ctypes.c_size_t),
        ("priority_class", wintypes.DWORD), ("scheduling_class", wintypes.DWORD),
    ]


class _ExtendedJobLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicJobLimits), ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


def _run_in_job(command: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    process = None
    try:
        limits = _ExtendedJobLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())  # JobObjectExtendedLimitInformation
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=NO_WINDOW, **_console_output(),
        )
        # The host waits for stdin before it can create any children.
        if not kernel.AssignProcessToJobObject(job, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        stdout, stderr = process.communicate("start\n", timeout=timeout)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    finally:
        kernel.CloseHandle(job)
        if process is not None:
            process.kill()  # Also covers failure before the process was assigned to the job.
            process.communicate()


_DRIVER = r"""
$ErrorActionPreference = 'Stop'
if ([Console]::ReadLine() -ne 'start') {{ exit 2 }}
$engineDir = '{engine}'
foreach ($name in @({assemblies})) {{
    [Reflection.Assembly]::LoadFrom((Join-Path $engineDir $name)) | Out-Null
}}
$loader = [Reflection.Assembly]::LoadFrom((Join-Path $engineDir 'pyRevitLoader.dll'))
$zipPath = '{stdlib}'
$stream = $loader.GetManifestResourceStream('pyRevitLoader.python_2712pr_lib.zip')
if ($null -eq $stream) {{ throw 'embedded IronPython stdlib resource not found' }}
$file = [IO.File]::Create($zipPath)
try {{ $stream.CopyTo($file) }} finally {{ $file.Dispose(); $stream.Dispose() }}
$engine = [IronPython.Hosting.Python]::CreateEngine()
$paths = New-Object 'System.Collections.Generic.List[string]'
$paths.Add($zipPath)
$engine.SetSearchPaths($paths)
$scope = $engine.CreateScope()
$engine.CreateScriptSourceFromFile('{script}').Execute($scope) | Out-Null
"""


def _quote_powershell(path: Path) -> str:
    return str(path).replace("'", "''")


def run_script(source: str, runtime: str, timeout: float) -> subprocess.CompletedProcess[str]:
    """Run IronPython source on an available engine; bound the process tree's lifetime."""
    engine = engine_dir(runtime)
    if engine is None:
        raise RuntimeError(f"Cannot find the pyRevit {runtime} engine")
    with tempfile.TemporaryDirectory(prefix="formwork-ironpython-") as temp:
        script = Path(temp) / "script.py"
        script.write_text(source, encoding="ascii")
        stdlib = Path(temp) / "stdlib.zip"
        # pyRevitLoader embeds the stdlib; each host puts it on sys.path as pyRevit does.
        if runtime == NETCORE:
            dotnet = _dotnet()
            if dotnet is None:
                raise RuntimeError("Cannot find dotnet")
            host = _build_host(dotnet, engine)
            command = [str(dotnet), str(host), str(engine), str(stdlib), str(script)]
        else:
            driver = _DRIVER.format(
                engine=_quote_powershell(engine),
                assemblies=", ".join(f"'{name}'" for name in ENGINE_ASSEMBLIES),
                stdlib=_quote_powershell(stdlib),
                script=_quote_powershell(script),
            )
            # Inline rather than -File: some endpoint policies block child .ps1 execution.
            encoded = base64.b64encode(driver.encode("utf-16-le")).decode("ascii")
            command = [str(_powershell()), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
        return _run_in_job(command, timeout)
