"""회의 녹음 요약을 실제 로컬 모델로 확인하는 수동 스크립트. 자동 시험(pytest)에는 들어가지 않는다.

세 가지 쓰임:

1) 서버 전체 경로: 켜 둔 개발 서버에 회의를 만들고 녹음을 올린 뒤, 끝날 때까지 상태를 물으며 시간과 GPU 메모리를 잰다.
   uv run python scripts/try_recording.py server --url http://127.0.0.1:8011 --audio 회의.m4a
   (서버는 NAMECARD_ENVIRONMENT=dev, NAMECARD_SPEECH_PROVIDER=local, NAMECARD_SUMMARY_PROVIDER=ollama로
   `uv run --group local-ai uvicorn namecard_server.main:app --port 8011`처럼 켠다. X-Dev-User 시험 사용자를 쓴다)

2) 요약만: 글 파일을 요약기에 바로 넣어 요약과 시간을 본다. 기본은 이 컴퓨터의 Ollama.
   uv run python scripts/try_recording.py summary --text 대본.txt [--provider claude]
   (claude는 실제 API를 불러 요금이 난다. 환경 변수 NAMECARD_ANTHROPIC_API_KEY가 있어야 한다)

3) 녹음 파일 만들기: 윈도우 음성 합성(SAPI)으로 대본을 읽어 wav를 만든다. 한국어 음성이 설치돼 있어야 한다.
   uv run python scripts/try_recording.py make-audio --text 대본.txt --out 회의.wav [--voice 이름]
"""

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

DEV_USER = "00000000-0000-4000-8000-0000000000f1"


def _request(method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> dict:
    req = urllib.request.Request(url, data=body, method=method, headers={"X-Dev-User": DEV_USER, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310 (로컬 개발 서버)
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {url} → {e.code} {e.read().decode('utf-8', 'replace')}") from e


class GpuWatcher:
    """nvidia-smi로 1초마다 GPU 메모리 사용량을 읽어 가장 큰 값을 남긴다."""

    def __init__(self) -> None:
        self.peak_mb = 0
        self.baseline_mb = self._read()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @staticmethod
    def _read() -> int:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=10, check=True,
            ).stdout
            return int(out.strip().splitlines()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return 0

    def _run(self) -> None:
        while not self._stop.is_set():
            self.peak_mb = max(self.peak_mb, self._read())
            self._stop.wait(1)

    def __enter__(self) -> "GpuWatcher":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()


def _duration_seconds(audio: Path) -> int:
    import av  # faster-whisper와 함께 설치된다(local-ai 그룹)

    with av.open(str(audio)) as container:
        return max(1, round(container.duration / 1_000_000))


def run_server(args: argparse.Namespace) -> None:
    audio = Path(args.audio)
    media = {".m4a": "audio/mp4", ".wav": "audio/wav", ".aac": "audio/aac"}[audio.suffix.lower()]
    duration = _duration_seconds(audio)
    base = args.url.rstrip("/")
    meeting = _request(
        "POST", f"{base}/meetings",
        json.dumps({
            "title": args.title, "starts_at": "2026-12-01T10:00:00+09:00", "ends_at": "2026-12-01T11:00:00+09:00",
            "time_zone": "Asia/Seoul",
        }).encode(),
        {"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
    )
    url = f"{base}/meetings/{meeting['id']}/recording"
    print(f"녹음 {audio.name}: {duration}초, {audio.stat().st_size / 1024:.0f}KB")
    with GpuWatcher() as gpu:
        started = time.monotonic()
        _request("POST", f"{url}?duration_seconds={duration}", audio.read_bytes(), {"Content-Type": media})
        marks: dict[str, float] = {}
        status = ""
        while True:
            got = _request("GET", url)
            if got["status"] != status:
                status = got["status"]
                marks[status] = time.monotonic() - started
                print(f"  {marks[status]:6.1f}초: {status}")
            if status in ("done", "failed"):
                break
            time.sleep(1)
    print(f"GPU 메모리: 시작 {gpu.baseline_mb}MB, 가장 많을 때 {gpu.peak_mb}MB")
    if "summarizing" in marks:
        print(f"글로 바꾸기 {marks['summarizing']:.1f}초, 요약 {marks[status] - marks['summarizing']:.1f}초")
    if got["error"]:
        print("실패 이유:", got["error"])
    print("\n=== 전체 글 ===\n" + got["transcript"])
    print("\n=== 요약 ===\n" + got["summary"])


def run_summary(args: argparse.Namespace) -> None:
    text = Path(args.text).read_text(encoding="utf-8")
    if args.provider == "claude":
        from namecard_server.recordings.infra.claude import ClaudeSummarizer
        from namecard_server.recordings.infra.settings import RecordingSettings

        key = RecordingSettings().api_key()
        if key is None:
            raise SystemExit("NAMECARD_ANTHROPIC_API_KEY가 없습니다")
        summarizer = ClaudeSummarizer(key)
    else:
        from namecard_server.recordings.infra.ollama import OllamaSummarizer

        summarizer = OllamaSummarizer(args.ollama_url, args.model)
    with GpuWatcher() as gpu:
        started = time.monotonic()
        summary = summarizer.summarize(text, args.title)
        took = time.monotonic() - started
    print(f"글 {len(text)}자 요약: {took:.1f}초, GPU 메모리 가장 많을 때 {gpu.peak_mb}MB\n")
    print(summary)


def run_make_audio(args: argparse.Namespace) -> None:
    out = Path(args.out).resolve()
    voice = f"$s.SelectVoice('{args.voice}');" if args.voice else ""
    # 대본은 파일로 넘겨 명령 줄에 글이 들어가지 않게 한다
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"{voice}"
        "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono');"
        f"$s.SetOutputToWaveFile('{out}', $fmt);"
        f"$s.Speak([IO.File]::ReadAllText('{Path(args.text).resolve()}'));"
        "$s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    print(f"만듦: {out} ({_duration_seconds(out)}초)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("server")
    s.add_argument("--url", default="http://127.0.0.1:8011")
    s.add_argument("--audio", required=True)
    s.add_argument("--title", default="신제품 출시 준비 회의")
    m = sub.add_parser("summary")
    m.add_argument("--text", required=True)
    m.add_argument("--title", default="신제품 출시 준비 회의")
    m.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    m.add_argument("--model", default="exaone3.5:7.8b")
    m.add_argument("--provider", choices=["ollama", "claude"], default="ollama")
    a = sub.add_parser("make-audio")
    a.add_argument("--text", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--voice", default="")
    args = parser.parse_args()
    {"server": run_server, "summary": run_summary, "make-audio": run_make_audio}[args.command](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    main()
