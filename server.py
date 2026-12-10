#!/usr/bin/env python3
"""Local sysadmin MCP server built with the official MCP Python SDK.

Exposes environment-variable management and ANSYS/FlexNet license diagnostics.
Transport: stdio (newline-delimited JSON-RPC handled by the SDK).
"""

import glob
import os
import re
import socket
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None

SERVER_NAME = "local-sysadmin"

server = MCPServer(
    name=SERVER_NAME,
    title="Local Sysadmin",
    description="Manage Windows environment variables and inspect ANSYS licensing.",
    version="2.0.0",
)

Scope = Annotated[
    Literal["User", "Machine", "Process"],
    Field(description="Scope: User (current user), Machine (all users), or Process (server only)."),
]


def _expand(path: str) -> str:
    return os.path.abspath(os.path.expandvars(os.path.expanduser(path)))


def _broadcast_environment_change() -> None:
    """Notify Windows that the environment block changed."""
    try:
        import ctypes

        hwnd_broadcast = 0xFFFF
        wm_setting_change = 0x001A
        smto_abort_if_hung = 0x0002
        user32 = ctypes.windll.user32
        user32.SendMessageTimeoutW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_void_p,
        ]
        user32.SendMessageTimeoutW(
            hwnd_broadcast, wm_setting_change, None, "Environment",
            smto_abort_if_hung, 1000, None,
        )
    except Exception:
        pass


def _open_registry_key(scope: str, write: bool):
    if winreg is None:
        raise RuntimeError("Windows registry access is unavailable on this platform.")
    if scope == "User":
        root, subkey = winreg.HKEY_CURRENT_USER, "Environment"
    elif scope == "Machine":
        root, subkey = (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        )
    else:
        raise ValueError("scope must be User, Machine, or Process")
    access = winreg.KEY_SET_VALUE if write else winreg.KEY_READ
    return winreg.OpenKey(root, subkey, 0, access)


@server.tool(description="Set a Windows environment variable at User, Machine, or Process scope.")
def set_env_var(
    name: Annotated[str, Field(description="Variable name.")],
    value: Annotated[str, Field(description="Variable value.")],
    scope: Scope = "User",
) -> str:
    if not name or not isinstance(name, str):
        raise ValueError("name must be a non-empty string")
    if not isinstance(value, str):
        value = str(value)
    if scope == "Process":
        os.environ[name] = value
        return f"Process environment variable {name} set for this server process only."
    key = _open_registry_key(scope, True)
    try:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    finally:
        winreg.CloseKey(key)
    _broadcast_environment_change()
    return f"{scope} environment variable {name} set to: {value}"


@server.tool(description="Read an environment variable from User, Machine, or Process scope.")
def get_env_var(
    name: Annotated[str, Field(description="Variable name.")],
    scope: Scope = "User",
) -> str:
    if not name or not isinstance(name, str):
        raise ValueError("name must be a non-empty string")
    if scope == "Process":
        value = os.environ.get(name)
    else:
        key = _open_registry_key(scope, False)
        try:
            try:
                value, _ = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                value = None
        finally:
            winreg.CloseKey(key)
    if value is None:
        return f"{scope} environment variable {name} is not set."
    return f"{scope} environment variable {name} = {value}"


@server.tool(description="Test whether a TCP host:port is reachable from this machine.")
def check_tcp_port(
    host: Annotated[str, Field(description="Hostname or IP address.")],
    port: Annotated[int, Field(description="TCP port number.")],
    timeout: Annotated[float, Field(description="Timeout in seconds. Defaults to 3.")] = 3.0,
) -> str:
    if not host:
        raise ValueError("host must be a non-empty string")
    port = int(port)
    timeout = float(timeout)
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            local = sock.getsockname()
            return (
                f"TCP {host}:{port} is reachable from this machine "
                f"(local endpoint {local[0]}:{local[1]})."
            )
    except Exception as exc:
        return f"TCP {host}:{port} is unreachable: {type(exc).__name__}: {exc}"


@server.tool(
    description=(
        "Summarize the latest ANSYS licensing client log, including license search "
        "paths and checked-out features."
    )
)
def parse_ansys_license_log(
    log_path: Annotated[
        str | None,
        Field(
            description=(
                "Optional explicit log path. Defaults to the newest ansyscl*.log "
                "under %TEMP%\\.ansys."
            )
        ),
    ] = None,
) -> str:
    if log_path:
        path = _expand(log_path)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Log file not found: {path}")
    else:
        temp_dir = os.environ.get("TEMP") or os.environ.get("TMP") or ""
        base = os.path.join(temp_dir, ".ansys")
        candidates = glob.glob(os.path.join(base, "ansyscl*.log"))
        if not candidates:
            raise FileNotFoundError(f"No ansyscl*.log found under {base}")
        path = max(candidates, key=os.path.getmtime)

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()

    fnp_paths = [
        line.strip()
        for line in lines
        if "ANSYSCL_FNP_PATH=" in line or "ANSYSCL_FNP_PATH_USED=" in line
    ]
    checkouts, split_checkouts = [], []
    for line in lines:
        parts = line.split()
        if len(parts) >= 4 and parts[2] == "CHECKOUT":
            checkouts.append(parts[3])
        elif len(parts) >= 4 and parts[2] == "SPLIT_CHECKOUT":
            split_checkouts.append(parts[3])
    unreachable = [
        line.strip()
        for line in lines
        if "Unable to connect to FLEXlm path" in line
    ]

    summary = [f"Log: {path}", f"Total lines: {len(lines)}", "License search paths:"]
    summary.extend(f"  {item}" for item in fnp_paths if item)
    summary.append(
        f"CHECKOUT features ({len(checkouts)}): "
        f"{', '.join(checkouts) if checkouts else 'none'}"
    )
    summary.append(
        f"SPLIT_CHECKOUT features ({len(split_checkouts)}): "
        f"{', '.join(split_checkouts) if split_checkouts else 'none'}"
    )
    summary.append(f"Unreachable server notices ({len(unreachable)}):")
    summary.extend(f"  {item}" for item in unreachable if item)
    return "\n".join(summary)


@server.tool(description="Check whether a FlexNet license file contains the required features.")
def verify_license_file(
    path: Annotated[str, Field(description="Path to the license file.")],
    required_features: Annotated[
        list[str] | None,
        Field(description="Feature names that must be present."),
    ] = None,
) -> str:
    path = _expand(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"License file not found: {path}")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    features = set(
        re.findall(r"^\s*(?:INCREMENT|FEATURE)\s+(\S+)", text, flags=re.MULTILINE)
    )
    lines = [f"License file: {path}", f"Distinct features found: {len(features)}"]
    if required_features:
        required = [str(item) for item in required_features]
        missing = [item for item in required if item not in features]
        if missing:
            lines.append("Missing required features: " + ", ".join(missing))
        else:
            lines.append("All required features are present: " + ", ".join(required))
    else:
        lines.append("First features (up to 20): " + ", ".join(sorted(features)[:20]))
    return "\n".join(lines)


if __name__ == "__main__":
    server.run(transport="stdio")
