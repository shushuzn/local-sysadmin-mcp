param(
    [string]$Python = "C:\Users\35234\.workbuddy\binaries\python\versions\3.13.12\python.exe",
    [string]$IndexUrl = "https://pypi.tuna.tsinghua.edu.cn/simple",
    [string]$Requirements = (Join-Path $PSScriptRoot "requirements.txt")
)

# 默认使用清华 PyPI 镜像安装本项目的 Python 依赖。
$ErrorActionPreference = "Stop"
$uv = "C:\Users\35234\AppData\Local\hermes\bin\uv.exe"

Write-Host "Python: $Python"
Write-Host "Index : $IndexUrl (默认清华源)"

if (Test-Path $uv) {
    & $uv pip install --python $Python --index-url $IndexUrl -r $Requirements
    if ($LASTEXITCODE -eq 0) {
        Write-Host "依赖安装完成（清华源，uv）。"
        exit 0
    }
    Write-Host "uv 安装失败，尝试回退到 pip ..."
}

& $Python -m pip install -i $IndexUrl -r $Requirements
if ($LASTEXITCODE -eq 0) {
    Write-Host "依赖安装完成（清华源，pip）。"
} else {
    Write-Host "安装失败。请检查网络或手动执行："
    Write-Host ('  "{0}" pip install --python "{1}" --index-url {2} -r "{3}"' -f $uv, $Python, $IndexUrl, $Requirements)
    exit 1
}
