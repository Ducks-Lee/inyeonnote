#!/usr/bin/env bash
# 두 폰 NFC 시험 도우미. `source scripts/phone/nfc_lib.sh` 한 뒤 함수를 부른다.
# 받는 폰과 보내는 폰의 adb 주소는 NFC_X(USB 폰 시리얼), NFC_G(무선 폰 주소:포트)로 정한다.
# 자기 폰 값은 같은 폴더의 devices.local.sh(저장소에 올리지 않음)에 NFC_X=…, NFC_G=… 로 적어 두면 읽는다.
#
# 지켜야 할 것(여러 번 틀린 점)
# - 시작할 때 nfc_prepare: 무선 연결, 서버 역방향 연결(adb reverse, 다시 연결할 때마다 사라짐), 화면 유지, 잠금 확인
# - 맞댄 채 앱을 강제 종료하거나 재설치하지 않는다. 앱이 뜨기 전 틈에 시스템 태그 창이 떠서 앱을 덮는다
# - USB 폰의 NFC를 껐다 켜도(nfc_refind) 무선 폰은 상대를 새로 감지하지 않는다. 떼었다 대기는 사람이 해야 한다
#   앱에서 다시 읽게 하려면 받기 화면에 다시 들어간다. 앱 밖(설정, 홈)으로 나갈 때는 먼저 USB 폰 NFC를 끈다
# - 버튼은 화면 글자로 찾아 누르고(nfc_tap), 누른 뒤 도착한 화면을 nfc_expect로 확인한다
# - 시스템 태그 창 수는 events 기록으로 센다(nfc_tagviewer_count). 일반 로그 줄 수로 세면 틀린다
# - 시험용 설정은 모든 시험이 끝난 뒤 nfc_restore로 되돌린다
export MSYS_NO_PATHCONV=1
ADB="${ADB:-$LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe}"
_nfc_dir="$(dirname "${BASH_SOURCE[0]}")"
[ -f "$_nfc_dir/devices.local.sh" ] && . "$_nfc_dir/devices.local.sh"
NFC_X="${NFC_X:-USB-SERIAL}"
NFC_G="${NFC_G:-192.168.0.20:5555}"

nfc_wait() { timeout "$1" tail -f /dev/null; return 0; }
nfc_adb() { timeout 15 "$ADB" "$@"; }

# 화면 글자와 위치: "글자 [x1,y1][x2,y2]"
nfc_screen() {
    nfc_adb -s "$1" shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
    nfc_adb -s "$1" exec-out cat /sdcard/ui.xml | grep -oE 'text="[^"]+"[^>]*bounds="[^"]+"' | sed -E 's/text="([^"]+)".*bounds="([^"]+)"/\1 \2/'
}

# 글자로 버튼을 찾아 누른다. 없으면 위아래로 넘기며 찾는다. 못 찾으면 실패(1)
nfc_tap() {
    local dev=$1 label=$2 b i
    for i in 1 2 3 4 5 6 7; do
        b=$(nfc_screen "$dev" | grep "^$label \[" | head -1 | grep -oE '[0-9]+' | tr '\n' ' ')
        [ -n "$b" ] && break
        # 처음 두 번은 위로, 그다음은 아래로 넘기며 찾는다
        if [ "$dev" = "$NFC_G" ]; then
            if [ $i -le 2 ]; then nfc_adb -s "$dev" shell input swipe 1100 400 1100 600 600
            else nfc_adb -s "$dev" shell input swipe 1100 600 1100 400 600; fi
        else
            if [ $i -le 2 ]; then nfc_adb -s "$dev" shell input swipe 600 900 600 1500 400
            else nfc_adb -s "$dev" shell input swipe 600 1500 600 900 400; fi
        fi
        nfc_wait 1
    done
    [ -z "$b" ] && { echo "실패: $dev 화면에 [$label] 없음"; return 1; }
    set -- $b
    nfc_adb -s "$dev" shell input tap $(( ($1 + $3) / 2 )) $(( ($2 + $4) / 2 ))
}

# 화면에 글자가 있는지 확인. 없으면 지금 화면 앞부분을 보여 주고 실패(1)
nfc_expect() {
    local dev=$1 text=$2
    if nfc_screen "$dev" | grep -q "$text"; then return 0; fi
    echo "실패: $dev 화면에 '$text' 없음. 지금 화면: $(nfc_screen "$dev" | head -3 | cut -d'[' -f1 | tr '\n' '/')"
    return 1
}

nfc_focus() { nfc_adb -s "$1" shell 'dumpsys window | grep mCurrentFocus' | grep -oE '[a-z.]+/[A-Za-z.]+'; }
nfc_tagviewer_count() { nfc_adb -s "$NFC_G" logcat -b events -d | grep -c "wm_create_activity.*TagViewer"; }
nfc_clear_logs() { nfc_adb -s "$NFC_X" logcat -c; nfc_adb -s "$NFC_G" logcat -c; }
# 앱의 NFC 기록(읽기/보내기 결과)
nfc_app_log() { nfc_adb -s "$1" logcat -d -s NamecardNfc | grep -E "읽기|보내기" | sed -E 's/^.*NamecardNfc: //' | tr '\n' ';'; }
nfc_refind() { nfc_adb -s "$NFC_X" shell svc nfc disable; nfc_wait 2; nfc_adb -s "$NFC_X" shell svc nfc enable; }

# 시스템 태그 창이 떠 있으면 닫고 우리 앱을 앞으로
nfc_front() {
    local i
    for i in 1 2 3 4 5; do
        nfc_focus "$NFC_G" | grep -q TagViewer || break
        nfc_adb -s "$NFC_G" shell input keyevent 4; nfc_wait 2
    done
    nfc_adb -s "$NFC_X" shell am start -n dev.namecard.app/.MainActivity >/dev/null 2>&1
    nfc_adb -s "$NFC_G" shell am start -n dev.namecard.app/.MainActivity >/dev/null 2>&1
    nfc_wait 2
}

# 아래 탭(명함·교환·회의·인맥)이 보이는 첫 화면까지 [뒤로]를 누른다
nfc_tabs() {
    local dev=$1 i
    for i in 1 2 3 4; do
        nfc_screen "$dev" | grep -q "^인맥 \[" && return 0
        nfc_tap "$dev" "뒤로" >/dev/null || nfc_adb -s "$dev" shell input keyevent 4
        nfc_wait 2
    done
    nfc_expect "$dev" "인맥"
}

nfc_prepare() {
    timeout 15 "$ADB" connect "$NFC_G" >/dev/null
    local d
    for d in "$NFC_X" "$NFC_G"; do nfc_adb -s "$d" reverse tcp:8000 tcp:8000 >/dev/null; done
    nfc_adb -s "$NFC_G" shell settings put system screen_off_timeout 1800000
    nfc_adb -s "$NFC_X" shell svc power stayon usb
    for d in "$NFC_X" "$NFC_G"; do
        if nfc_adb -s "$d" shell dumpsys window | grep -q "isKeyguardShowing=true"; then
            echo "실패: $d 잠김. 사용자에게 잠금 해제를 부탁할 것"; return 1
        fi
    done
    echo "준비 끝: 두 폰 연결, 서버 연결, 잠금 풀림"
}

nfc_restore() {
    nfc_adb -s "$NFC_X" shell svc nfc enable
    nfc_adb -s "$NFC_X" shell svc power stayon false
    nfc_adb -s "$NFC_G" shell settings put system screen_off_timeout 60000
    echo "되돌림: 샤오미 화면 유지 $(nfc_adb -s "$NFC_X" shell settings get global stay_on_while_plugged_in), 갤럭시 화면 꺼짐 $(nfc_adb -s "$NFC_G" shell settings get system screen_off_timeout)ms"
}
