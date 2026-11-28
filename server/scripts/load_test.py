"""로컬 부하 시험. 시험 사용자 여러 명이 동시에 명함 목록 보기, 명함 만들기, 웹 명함 열기를 반복한다.

개발 환경(NAMECARD_ENVIRONMENT=dev)의 시험 사용자(X-Dev-User)를 쓴다. 개발 DB를 더럽히지 않게 부하 시험 전용 DB로
띄운 서버에 돌린다. 공용 요청 횟수 제한은 끄고(NAMECARD_RATE_LIMIT_ENABLED=false) 돌린다.
웹 명함 열기에는 따로 접속 주소마다 1분 60번 제한이 있어, 넘은 요청은 "막힘"으로 따로 센다.

실행: uv run --with httpx python scripts/load_test.py --base http://127.0.0.1:8020 --seconds 15
로그인 토큰을 쓰는 방식은 아직 없어 배포 환경(dev가 아닌 서버)에는 그대로 쓸 수 없다.
결과 기록: docs/load-test.md
"""

import argparse
import asyncio
import time
import uuid

import httpx


async def setup(c: httpx.AsyncClient, users: list[str], cards_each: int) -> list[str]:
    tokens = []
    for u in users:
        h = {"X-Dev-User": u}
        for i in range(cards_each):
            r = await c.post(
                "/cards",
                headers={**h, "Idempotency-Key": str(uuid.uuid4())},
                json={"name": f"{u}-{i}", "company": "부하시험", "phones": [f"010-0000-{i:04d}"]},
            )
            r.raise_for_status()
        r = await c.put("/me/card", headers=h, json={"name": u, "company": "부하시험", "public_fields": ["name", "company"]})
        r.raise_for_status()
        tokens.append(r.json()["link_token"])
    return tokens


async def worker(c, kind, user, token, stop, lat, counts):
    h = {"X-Dev-User": user}
    while time.perf_counter() < stop:
        t = time.perf_counter()
        try:
            if kind == "목록":
                r = await c.get("/cards", headers=h)
            elif kind == "만들기":
                r = await c.post("/cards", headers={**h, "Idempotency-Key": str(uuid.uuid4())}, json={"name": "새명함"})
            else:
                r = await c.get(f"/c/{token}")
            status = r.status_code
        except httpx.HTTPError:
            status = 0
        end = time.perf_counter()
        if end > stop:  # 마감 뒤에 끝난 요청은 세지 않는다(처리량을 부풀리지 않게)
            break
        result = "막힘" if status == 429 else "실패" if status == 0 or status >= 400 else "성공"
        counts[result] += 1
        if result == "성공":  # 응답 시간은 성공한 요청만 모은다(빠른 429가 섞이지 않게)
            lat.append((end - t) * 1000)


async def scenario(base, kind, conc, seconds, users, tokens):
    lat: list[float] = []
    counts = {"성공": 0, "막힘": 0, "실패": 0}
    limits = httpx.Limits(max_connections=conc, max_keepalive_connections=conc)
    async with httpx.AsyncClient(base_url=base, timeout=30, limits=limits) as c:
        stop = time.perf_counter() + seconds
        await asyncio.gather(*(
            worker(c, kind, users[i % len(users)], tokens[i % len(tokens)], stop, lat, counts) for i in range(conc)
        ))
    lat.sort()

    def p(q: float) -> str:
        return f"{lat[min(len(lat) - 1, int(len(lat) * q))]:.1f}" if lat else "-"

    print(
        f"| {kind} | {conc} | {counts['성공'] / seconds:.1f} | {p(0.5)} | {p(0.95)} | {p(0.99)} "
        f"| {counts['성공']} | {counts['막힘']} | {counts['실패']} |"
    )


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8020")
    ap.add_argument("--seconds", type=float, default=15)
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--cards", type=int, default=30, help="사용자마다 미리 만들 명함 수")
    args = ap.parse_args()
    users = [f"load-{uuid.uuid4().hex[:6]}-{i}" for i in range(args.users)]
    async with httpx.AsyncClient(base_url=args.base, timeout=30) as c:
        tokens = await setup(c, users, args.cards)
    print(f"준비: 사용자 {args.users}명, 명함 {args.cards}장씩\n")
    print("| 요청 | 동시 사용자 | 초당 성공 건수 | 중간(ms) | 95%(ms) | 99%(ms) | 성공 | 막힘(429) | 실패 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for kind in ["목록", "만들기", "웹 명함"]:
        for conc in [1, 10, 50]:
            await scenario(args.base, kind, conc, args.seconds, users, tokens)


if __name__ == "__main__":
    asyncio.run(main())
