<#
docx 를 열어 쪽수를 세고 PDF 로 내보낸다.

왜 스크립트인가. 이 절차는 SKILL.md 10절에 글로 적혀 있었는데, 서로 다른 하네스
두 곳(3차 Claude Code, 6차 OpenCode)이 연달아 그 절차를 밟지 않고 Word 를 바로
띄웠다가 멈췄다. 6차에서는 Word 가 1시간 반 동안 응답 없이 서 있었고 PDF 가
만들어지지 않았다. 글로 적힌 절차는 지켜지지 않는다는 것이 두 번 확인됐으므로
한 번의 호출로 바꾼다.

이 스크립트가 보장하는 것 셋.
  1. Word 를 띄우기 전에 항상 정리한다. 조건문 없이 매번 한다.
  2. 시간 제한을 건다. COM 작업을 별도 프로세스에서 돌리고 제한을 넘기면 죽인다.
     보이지 않는 대화상자 앞에서 영원히 기다리는 일이 생기지 않는다.
  3. 어떻게 끝나든 Word 를 남기지 않는다. 남기면 다음 실행이 같은 자리에서 막힌다.

쓰기:
  powershell -ExecutionPolicy Bypass -File scripts\export_pdf.ps1 `
      -Docx results\report\report_v1.docx -Pdf results\report\report_v1.pdf

종료 코드 0 = PDF 를 만들었고 쪽수가 상한 이내다. 1 = 그 밖의 모든 경우.
#>

[CmdletBinding()]
param(
    [string]$Docx = "results\report\report_v1.docx",
    [string]$Pdf  = "results\report\report_v1.pdf",
    [int]$MaxPages = 20,
    [int]$TimeoutSec = 300
)

$ErrorActionPreference = "Stop"

# 콘솔 코드페이지가 cp949라 한글 출력이 깨진다. 다른 스크립트들과 같이 UTF-8로 맞춘다.
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

# 상대 경로로 받으면 호출한 셸의 현재 폴더에 달리므로, 여기서 절대 경로로 굳힌다.
# Resolve-Path 는 없는 파일에 실패하니 PDF 쪽은 디렉터리만 확인한다.
if (-not (Test-Path $Docx)) {
    Write-Output "docx 가 없다: $Docx"
    Write-Output "먼저 md_to_docx.py 로 만든다."
    exit 1
}
$Docx = (Resolve-Path $Docx).Path
$pdfDir = Split-Path $Pdf -Parent
if (-not $pdfDir) { $pdfDir = "." }
if (-not (Test-Path $pdfDir)) {
    Write-Output "PDF 를 둘 폴더가 없다: $pdfDir"
    exit 1
}
$Pdf = Join-Path (Resolve-Path $pdfDir).Path (Split-Path $Pdf -Leaf)
$docDir = Split-Path $Docx -Parent


function Clear-WordState {
    <#
      멈춘 Word, 잠금 찌꺼기, 강제 종료로 쌓인 복구 항목을 치운다.
      복구 항목이 남아 있으면 Word 가 작업창을 띄우려다 멈춘다. DisplayAlerts
      로는 꺼지지 않으므로 레지스트리에서 지워야 한다.
    #>
    param([string]$Dir)

    Get-Process WINWORD -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2

    if ($Dir -and (Test-Path $Dir)) {
        Get-ChildItem $Dir -Force -Filter "~`$*" -ErrorAction SilentlyContinue |
            Remove-Item -Force -ErrorAction SilentlyContinue
    }

    Get-ChildItem "HKCU:\SOFTWARE\Microsoft\Office" -ErrorAction SilentlyContinue |
        Where-Object { $_.PSChildName -match '^\d+\.\d+$' } |
        ForEach-Object {
            foreach ($k in @("DocumentRecovery", "DisabledItems")) {
                Remove-Item "$($_.PSPath)\Word\Resiliency\$k" `
                    -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
}


Write-Output "Word 상태를 정리한다"
Clear-WordState -Dir $docDir

# 이전 PDF 를 치운다. 남겨 두면 내보내기가 실패해도 옛 파일이 있어 성공으로 보인다.
if (Test-Path $Pdf) { Remove-Item $Pdf -Force -ErrorAction SilentlyContinue }

Write-Output "Word 를 띄워 쪽수를 세고 내보낸다 (제한 $TimeoutSec 초)"

# 별도 프로세스에서 돌린다. 이 안에서 멈춰도 Stop-Job 으로 끊을 수 있다.
$job = Start-Job -ScriptBlock {
    param($doc, $pdf)
    $w = New-Object -ComObject Word.Application
    $w.Visible = $false
    $w.DisplayAlerts = 0
    try {
        # 인자 넷은 경로, ConfirmConversions, ReadOnly, AddToRecentFiles 다.
        # ConfirmConversions 를 켜 두면 변환 확인 대화상자가 떠서 멈춘다.
        # ReadOnly 로 열면 내보내기가 막힌다.
        $d = $w.Documents.Open($doc, $false, $false, $false)
        $d.Repaginate()
        "PAGES=$($d.ComputeStatistics(2))"
        $d.ExportAsFixedFormat($pdf, 17)
        $d.Close(0)
    } finally {
        $w.Quit()
        [System.Runtime.InteropServices.Marshal]::ReleaseComObject($w) | Out-Null
    }
} -ArgumentList $Docx, $Pdf

$done = Wait-Job $job -Timeout $TimeoutSec

if (-not $done) {
    Stop-Job $job -ErrorAction SilentlyContinue
    Remove-Job $job -Force -ErrorAction SilentlyContinue
    Write-Output ""
    Write-Output "실패: Word 가 $TimeoutSec 초 안에 끝내지 못했다."
    Write-Output "보이지 않는 대화상자 앞에서 멈춘 것이다. 정리하고 종료한다."
    Clear-WordState -Dir $docDir
    Write-Output "같은 명령을 그대로 다시 돌리면 같은 자리에서 멈춘다."
    Write-Output "Word 를 한 번 직접 띄워 대화상자가 뜨는지 보고 그것을 처리한 뒤 다시 돌린다."
    exit 1
}

$out = Receive-Job $job -ErrorAction SilentlyContinue 2>&1
Remove-Job $job -Force -ErrorAction SilentlyContinue

$pages = $null
foreach ($line in $out) {
    if ("$line" -match 'PAGES=(\d+)') { $pages = [int]$Matches[1] }
}

# Word 가 남아 있으면 다음 실행이 막히므로 여기서도 치운다.
Get-Process WINWORD -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue

if (-not (Test-Path $Pdf)) {
    Write-Output ""
    Write-Output "실패: PDF 가 만들어지지 않았다."
    Write-Output "Word 가 돌려준 것:"
    $out | ForEach-Object { Write-Output "  $_" }
    Write-Output ""
    Write-Output "PDF 를 연 프로그램(한PDF, Acrobat 등)이 파일을 잡고 있으면 내보내기가"
    Write-Output "실패한다. 그 프로그램을 닫고 다시 돌린다."
    exit 1
}

$size = (Get-Item $Pdf).Length
if ($null -eq $pages) {
    Write-Output ""
    Write-Output "실패: PDF 는 만들어졌으나 쪽수를 읽지 못했다. 쪽수를 확인하지 않은 제출본은"
    Write-Output "확정하지 않는다 (SKILL.md 10절 중단 조건)."
    exit 1
}

Write-Output ""
Write-Output "쪽수: $pages / 상한 $MaxPages"
Write-Output "PDF:  $Pdf  ($('{0:N0}' -f $size) 바이트)"

if ($pages -gt $MaxPages) {
    Write-Output ""
    Write-Output "실패: 쪽수가 상한을 넘었다. 본문을 깎기 전에 레이아웃부터 조정한다"
    Write-Output "(SKILL.md 10절의 조정 순서 표)."
    exit 1
}

Write-Output "통과"
exit 0
