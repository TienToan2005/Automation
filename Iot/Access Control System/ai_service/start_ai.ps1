# Chạy AI Service đã nối sẵn về backend.  Dùng:  .\start_ai.ps1
# Phải trùng LAB_SERVICE_TOKEN của backend (mặc định dev-service-token) và backend phải đang chạy ở cổng 8080.
# Gửi thêm kết quả lên ThingsBoard (tùy chọn):  .\start_ai.ps1 -ThingsBoard "http://127.0.0.1:9080/api/v1/<TOKEN>/telemetry"
param(
    # 127.0.0.1 chứ không phải localhost: Windows thử IPv6 trước, mỗi lần gửi chậm thêm ~2 giây khi backend chỉ nghe IPv4
    [string]$Backend = "http://127.0.0.1:8080",
    [string]$Token = "",     # để trống = tự lấy LAB_SERVICE_TOKEN trong .env ở thư mục gốc, không có thì dùng dev-service-token
    [string]$Camera = "0",
    [string]$ThingsBoard = "",
    # Camera lắp ngược / nghiêng: xoay hình theo chiều kim đồng hồ (0, 90, 180, 270). Ví dụ board gắn lộn đầu trong mô hình: -Rotate 180
    [int]$Rotate = -1,      # -1 = tu dong: camera ESP32 (URL) xoay 180 vi board gan nguoc trong mo hinh; webcam laptop giu nguyen
    [switch]$Mirror     # lật trái-phải (soi gương) sau khi xoay
)

# Đọc một khóa trong .env gốc của dự án (chỉ cần khi không truyền tham số). Không in giá trị ra màn hình.
function Get-DotEnv([string]$Name) {
    $file = Join-Path $PSScriptRoot "..\.env"
    if (-not (Test-Path $file)) { return "" }
    $line = Select-String -Path $file -Pattern "^$Name=" | Select-Object -First 1
    if ($line) { return $line.Line.Split("=", 2)[1].Trim() }
    return ""
}

$tokenFrom = "tham số"
if (-not $Token) {
    $Token = Get-DotEnv "LAB_SERVICE_TOKEN"
    $tokenFrom = ".env"
    if (-not $Token) { $Token = "dev-service-token"; $tokenFrom = "mặc định dev" }
}
if (-not $ThingsBoard) { $ThingsBoard = Get-DotEnv "AI_THINGSBOARD_URL" }

$env:AI_BACKEND_EVENT_URL = "$Backend/api/v1/access/verify"
$env:AI_SERVICE_TOKEN = $Token
$env:AI_CAMERA = $Camera
if ($Rotate -lt 0) { $Rotate = $(if ($Camera -match "^https?://") { 180 } else { 0 }) }
$env:AI_CAMERA_ROTATE = "$Rotate"
$env:AI_CAMERA_MIRROR = $(if ($Mirror) { "1" } else { "0" })
if ($ThingsBoard) { $env:AI_THINGSBOARD_URL = $ThingsBoard }

Write-Host "Backend : $env:AI_BACKEND_EVENT_URL"
Write-Host "Camera  : $Camera"
Write-Host "Token   : lấy từ $tokenFrom"
if ($Rotate -ne 0 -or $Mirror) { Write-Host "Hinh    : xoay $Rotate do$(if ($Mirror) { ', lat trai-phai' })" }
if ($env:AI_THINGSBOARD_URL) { Write-Host ("ThingsBoard: " + ($env:AI_THINGSBOARD_URL -replace '/api/v1/[^/]+/telemetry', '/api/v1/***/telemetry')) }
Set-Location $PSScriptRoot
# Ưu tiên môi trường ảo của dự án (.venv ở thư mục gốc) nếu có, không thì dùng `python` đang trong PATH
$venvPy = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
if (Test-Path $venvPy) { & $venvPy main.py } else { python main.py }
