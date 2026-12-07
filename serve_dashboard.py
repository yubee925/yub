import json
import os
import re
import time
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8000
OPENAI_URL = "https://api.openai.com/v1/responses"
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_GEMINI_FALLBACK_MODELS = [
    model.strip()
    for model in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-2.0-flash").split(",")
    if model.strip()
]
KAKAO_API_URL = os.getenv("KAKAO_API_URL", "").strip()
DEFAULT_KAKAO_MODEL = os.getenv("KAKAO_MODEL", "kakao-custom")
KAKAO_AUTH_SCHEME = os.getenv("KAKAO_AUTH_SCHEME", "KakaoAK").strip() or "KakaoAK"
KAKAO_API_FORMAT = os.getenv("KAKAO_API_FORMAT", "messages").strip().lower()
GENERIC_API_URL = os.getenv("LLM_API_URL", "").strip()
GENERIC_API_KEY = os.getenv("LLM_API_KEY", "").strip()
GENERIC_MODEL = os.getenv("LLM_MODEL", "custom-model").strip() or "custom-model"
GENERIC_AUTH_HEADER = os.getenv("LLM_AUTH_HEADER", "Authorization").strip() or "Authorization"
GENERIC_AUTH_SCHEME = os.getenv("LLM_AUTH_SCHEME", "Bearer").strip()
GENERIC_API_FORMAT = os.getenv("LLM_API_FORMAT", "messages").strip().lower()


def build_guided_prompt(payload):
    record = payload["record"]
    question = payload["question"]
    topic = payload["topic"]
    response_mode = payload.get("response_mode", "guided")
    topic_label = payload.get("topic_label") or topic
    benchmark = payload.get("benchmark", {})
    ranking = payload.get("ranking", [])

    ranking_lines = []
    for item in ranking[:5]:
        ranking_lines.append(
            f"- {item['dong']}: 위험도 {item['risk_score']:.1f}, 등급 {item['risk_level']}, 주요 요인 {item['top2_drivers']}"
        )

    metrics = record.get("metrics", {})
    metric_lines = [
        f"- 인구: {metrics.get('인구')}",
        f"- 소비성향 비율: {metrics.get('소비성향')}",
        f"- 회전율: {metrics.get('회전율')}",
        f"- 영업기간 역지표: {metrics.get('영업기간 역지표')}",
        f"- 프랜차이즈비율: {metrics.get('프랜차이즈비율')}",
        f"- 유동인구: {metrics.get('유동인구')}",
        f"- 팝업비율: {metrics.get('팝업비율')}",
        f"- 팝업강도: {metrics.get('팝업강도')}",
    ]
    micro_cell = payload.get("micro_cell")
    if micro_cell:
        micro_lines = [
            f"- 격자 ID: {micro_cell.get('id')}",
            f"- 행/열 인덱스: {micro_cell.get('row_index')} / {micro_cell.get('col_index')}",
            f"- 격자 위험도: {micro_cell.get('grid_risk_score')}",
            f"- 격자 위험 등급: {micro_cell.get('grid_risk_level')}",
            f"- 동 위험도: {micro_cell.get('dong_risk_score')}",
            f"- 격자 가중치 W: {micro_cell.get('W')}",
            f"- 동 전체 W 합계: {micro_cell.get('dong_weight_sum')}",
            f"- 격자 가중치 비율: {micro_cell.get('grid_weight_share')}",
            f"- 상가밀도 점수 S: {micro_cell.get('S')}",
            f"- 팝업 점수 P: {micro_cell.get('P')}",
            f"- 역세권 점수 Rsub: {micro_cell.get('R_sub')}",
            f"- 대로변 점수 Rroad: {micro_cell.get('R_road')}",
            f"- 인접 역명: {micro_cell.get('station_name')}",
            f"- 역 거리(m): {micro_cell.get('station_distance_m')}",
            f"- 대로변 거리(m): {micro_cell.get('road_distance_m')}",
            f"- 상가수: {micro_cell.get('store_count')}",
        ]
    else:
        micro_lines = ["- 선택된 미시 격자 정보 없음"]

    seongsu_average = benchmark.get("seongsu_average")
    seongsu_text = (
        f"성수권 평균 위험도는 {seongsu_average:.1f}점입니다."
        if isinstance(seongsu_average, (int, float))
        else "성수권 평균 위험도 정보는 제공되지 않았습니다."
    )
    mode_rule = (
        "- 응답 모드가 준비된 질문 모드이므로 추천 질문 의도에 바로 답하고 3~5문장으로 압축한다."
        if response_mode == "guided"
        else "- 응답 모드가 자유 질문 모드이므로 사용자의 표현 의도를 해석하고, 선택 지역과 도움 분야에 맞춰 5~8문장으로 더 구체적으로 답한다.\n"
        "- 자유 질문이 창업, 입지, 정책, 비교, 소상공인 지원을 묻는 경우에도 데이터 범위를 벗어나지 않는 선에서 실무적으로 설명한다.\n"
        "- 선택 미시 격자 정보가 있으면 S, P, Rsub, Rroad, 격자 위험도, 격자 가중치 비율을 답변에 자연스럽게 반영한다."
    )

    return f"""
너는 성동구 젠트리피케이션 전조 탐지 대시보드의 한국어 상담 에이전트다.

답변 규칙:
- 반드시 한국어로 답한다.
- 질문에 직접 답한다.
- 응답 모드별 지침을 따른다.
- 이미 앞에서 설명한 점수/등급 안내를 매번 반복하지 말고, 질문에 바로 답하는 방식으로 시작한다.
- 점수와 등급은 꼭 필요한 경우에만 짧게 언급한다.
- 아래 제공된 데이터와 해석만 사용한다.
- 위험도 점수는 절대 위험이 아니라 성동구 내부 상대 비교 기반 전조 탐지 점수라고 설명한다.
- 성수동만 우대하는 모델이 아니라 주변 확산 전조를 함께 탐지하는 모델이라고 유지한다.
- '소득'이라고 단정하지 말고 '소비성향 비율' 또는 '상업·소비 지출 비율 프록시'로 표현한다.
- 정책 답변은 임대료 안정, 소상공인 보호, 공실률 모니터링, 문화상권 관리, 팝업스토어 관리 관점에서 답한다.
- 데이터에 없는 사실은 만들지 않는다.
- 마지막 문장은 반드시 완결된 문장으로 끝내고, 답변의 마지막 글자는 마침표로 마무리한다.

응답 모드:
- mode: {response_mode}
- 도움 분야: {topic_label}
{mode_rule}

질문:
{question}

상담 주제:
{topic}

선택 지역 정보:
- 행정동: {record['dong']}
- 위험도 점수: {record['risk_score']:.1f}
- 위험등급: {record['risk_level']}
- 보조 강도 점수: {record['intensity_score']:.1f}
- 보조 강도 등급: {record['intensity_level']}
- 주요 기여 TOP2: {record['top2_drivers']}
- 해석: {record['interpretation']}

세부 지표:
{chr(10).join(metric_lines)}

선택 미시 격자 정보:
{chr(10).join(micro_lines)}

비교 정보:
- {seongsu_text}
- 성수권 동 목록: {", ".join(benchmark.get("seongsu_dongs", []))}

위험도 상위권 참고:
{chr(10).join(ranking_lines)}
""".strip()


def is_complete_answer(text):
    if not text:
        return False
    stripped = text.strip()
    if stripped.endswith(("다.", "요.", "니다.", ".", "!", "?")):
        return True
    return False


def extract_gemini_text(data):
    candidates = data.get("candidates", [])
    for candidate in candidates:
        content = candidate.get("content", {})
        text_parts = []
        for part in content.get("parts", []):
            text = part.get("text", "").strip()
            if text:
                text_parts.append(text)
        if text_parts:
            return "\n".join(text_parts).strip(), candidate.get("finishReason")
    return "", None


def extract_kakao_text(data):
    if isinstance(data.get("text"), str):
        return data["text"].strip()
    if isinstance(data.get("answer"), str):
        return data["answer"].strip()
    if isinstance(data.get("output"), str):
        return data["output"].strip()
    if isinstance(data.get("generated_text"), str):
        return data["generated_text"].strip()

    generations = data.get("generations")
    if isinstance(generations, list):
        for item in generations:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                return item["text"].strip()

    choices = data.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message", {})
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"].strip()
            if isinstance(choice.get("text"), str):
                return choice["text"].strip()

    candidates = data.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if isinstance(candidate, dict) and isinstance(candidate.get("text"), str):
                return candidate["text"].strip()

    return ""


def build_short_retry_prompt(payload):
    record = payload["record"]
    question = payload["question"]
    return (
        "아래 질문에 한국어로 2~3문장만 사용해 간결하게 답하라. "
        "반드시 완결된 문장으로 끝내고 마지막 글자는 마침표로 마무리하라.\n\n"
        f"질문: {question}\n"
        f"행정동: {record['dong']}\n"
        f"위험도 점수: {record['risk_score']:.1f}\n"
        f"위험등급: {record['risk_level']}\n"
        f"보조 강도 점수: {record['intensity_score']:.1f}\n"
        f"주요 기여 TOP2: {record['top2_drivers']}\n"
        f"해석: {record['interpretation']}\n"
    )


def prettify_driver_text(text):
    return (
        str(text)
        .replace("인구(A)", "인구")
        .replace("소비성향(B)", "소비성향 비율")
        .replace("회전율(C)", "회전율")
        .replace("영업기간 역지표(D)", "영업기간 역지표")
        .replace("프랜차이즈(E)", "프랜차이즈비율")
        .replace("유동인구(F)", "유동인구")
        .replace("팝업비율(G1)", "팝업비율")
        .replace("팝업강도(G2)", "팝업강도")
    )


def prettify_interpretation(text):
    return prettify_driver_text(text)


def build_fallback_guided_answer(payload):
    record = payload["record"]
    question = payload["question"]
    topic = payload["topic"]
    drivers = prettify_driver_text(record["top2_drivers"])
    interpretation = prettify_interpretation(record["interpretation"])
    base = (
        f"{record['dong']}은 위험도 점수 {record['risk_score']:.1f}점, 위험등급 {record['risk_level']}, "
        f"보조 강도 점수 {record['intensity_score']:.1f}점입니다. "
        "이 점수는 절대적 위험이 아니라 성동구 내부 상대 비교 기반 전조 탐지 점수입니다."
    )

    if "현재 상태 요약" in question:
        return f"{base} 주요 기여 변수는 {drivers}이며, 해석상 {interpretation}"

    if "위험으로 나온 이유" in question:
        return (
            f"이 지역이 높게 나온 직접적인 이유는 {drivers}의 영향이 크게 반영됐기 때문입니다. "
            f"해석상 {interpretation} "
            "이 모델은 성수동만 높게 만드는 방식이 아니라, 주변 지역으로 확산되는 전조를 함께 탐지합니다."
        )
    if "성수동과 인접 지역의 차이" in question:
        return (
            f"성수권과 비교할 때도 이 지역은 {drivers}에서 상대적으로 강한 신호를 보입니다. "
            "즉, 성수동이 아니더라도 상권 변화와 유입 압력이 높으면 위험도가 높게 산출될 수 있습니다."
        )
    if "가장 큰 위험 요인" in question:
        return (
            f"{record['dong']}에서 가장 큰 위험 요인은 {drivers}입니다. "
            f"특히 {interpretation} "
            "이는 상권 변화와 젠트리피케이션 전조가 이미 비교적 강하게 나타나고 있음을 뜻합니다."
        )
    if "정책적으로 어떤 대응" in question:
        return (
            "정책적으로는 임대료 안정, 소상공인 보호, 공실률 모니터링, 문화상권 관리, 팝업스토어 관리 체계를 우선적으로 검토하는 것이 적절합니다. "
            f"특히 {drivers}와 연결된 변화 속도를 먼저 관리하는 접근이 필요합니다."
        )
    if "소상공인 관점" in question:
        return (
            "소상공인 관점에서는 임대차 안정 정보 제공, 경영 상담, 상권 변화 알림, 업종 전환 컨설팅이 우선입니다. "
            f"이 지역은 {drivers}가 핵심 신호이므로 해당 변화에 대한 조기 대응이 중요합니다."
        )
    if "높지만 성수동이 아닌 이유" in question:
        return (
            "이 모델은 특정 지명을 우대하지 않고 성동구 내부 전조 신호를 상대 비교합니다. "
            f"따라서 성수동이 아니더라도 {drivers}가 높으면 위험도 점수가 높게 나올 수 있습니다."
        )
    if topic == "comparison":
        return f"비교 관점에서 보면 이 지역은 {drivers}에서 성수권과 유사하거나 더 강한 신호를 보이는 편입니다."
    if topic == "policy_support":
        return "정책 대응은 임대료 안정, 소상공인 보호, 공실률 모니터링, 문화상권 관리 중심으로 보는 것이 적절합니다."
    if topic == "small_business":
        return "소상공인 지원은 임대차 상담, 상권 변화 대응, 매출 방어형 컨설팅 중심으로 설계하는 것이 적절합니다."
    return f"주요 기여 변수는 {drivers}이며, 해석상 {interpretation}"


def call_openai_guided_answer(payload):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    body = {
        "model": DEFAULT_MODEL,
        "input": [
            {
                "role": "system",
                "content": [
                    {
                        "type": "input_text",
                        "text": "You answer as a Korean policy and urban analytics assistant for a Seongdong-gu gentrification early-warning dashboard.",
                    }
                ],
            },
            {
                "role": "user",
                "content": [{"type": "input_text", "text": build_guided_prompt(payload)}],
            },
        ],
        "text": {"verbosity": "medium"},
    }

    request = Request(
        OPENAI_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))

    output_text = data.get("output_text")
    if output_text:
        return output_text.strip()

    for item in data.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                text = content.get("text", "").strip()
                if text:
                    return text
    raise RuntimeError("No text returned from OpenAI Responses API")


def call_gemini_guided_answer(payload):
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY is not set")

    body = {
        "systemInstruction": {
            "parts": [
                {
                    "text": "You answer as a Korean policy and urban analytics assistant for a Seongdong-gu gentrification early-warning dashboard."
                }
            ]
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": build_guided_prompt(payload)}],
            }
        ],
        "generationConfig": {
            "temperature": 0.4,
            "topP": 0.9,
            "maxOutputTokens": 700,
        },
    }

    last_error = None
    models_to_try = [DEFAULT_GEMINI_MODEL, *DEFAULT_GEMINI_FALLBACK_MODELS]

    for model in models_to_try:
        for attempt in range(3):
            request = Request(
                GEMINI_URL.format(model=model),
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                method="POST",
            )
            try:
                with urlopen(request, timeout=60) as response:
                    data = json.loads(response.read().decode("utf-8"))

                answer, finish_reason = extract_gemini_text(data)
                if answer and is_complete_answer(answer) and finish_reason != "MAX_TOKENS":
                    return answer, model
                if answer:
                    retry_body = {
                        **body,
                        "contents": [
                            {
                                "role": "user",
                                "parts": [{"text": build_short_retry_prompt(payload)}],
                            }
                        ],
                    }
                    retry_request = Request(
                        GEMINI_URL.format(model=model),
                        data=json.dumps(retry_body).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "x-goog-api-key": api_key,
                        },
                        method="POST",
                    )
                    with urlopen(retry_request, timeout=60) as retry_response:
                        retry_data = json.loads(retry_response.read().decode("utf-8"))
                    retry_answer, _ = extract_gemini_text(retry_data)
                    if retry_answer and is_complete_answer(retry_answer):
                        return retry_answer, model
                fallback_answer = build_fallback_guided_answer(payload)
                return fallback_answer, model
            except HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="ignore")
                last_error = HTTPError(exc.url, exc.code, detail, exc.hdrs, None)
                if exc.code in (429, 503) and attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
                if exc.code in (429, 503):
                    break
                raise

    if last_error:
        raise last_error
    raise RuntimeError("Gemini request failed without a usable response")


def build_kakao_request_body(payload):
    prompt = build_guided_prompt(payload)
    system_text = (
        "You answer as a Korean policy and urban analytics assistant for a "
        "Seongdong-gu gentrification early-warning dashboard."
    )

    if KAKAO_API_FORMAT == "prompt":
        return {
            "model": DEFAULT_KAKAO_MODEL,
            "prompt": prompt,
            "temperature": 0.4,
            "max_tokens": 700,
        }

    return {
        "model": DEFAULT_KAKAO_MODEL,
        "messages": [
            {"role": "system", "content": system_text},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
        "max_tokens": 700,
    }


def build_generic_request_body(payload):
    prompt = build_guided_prompt(payload)
    system_text = (
        "You answer as a Korean policy and urban analytics assistant for a "
        "Seongdong-gu gentrification early-warning dashboard."
    )

    if GENERIC_API_FORMAT == "prompt":
        return {
            "model": GENERIC_MODEL,
            "prompt": prompt,
            "temperature": 0.4,
            "max_tokens": 900,
        }

    if GENERIC_API_FORMAT == "input":
        return {
            "model": GENERIC_MODEL,
            "input": prompt,
            "temperature": 0.4,
            "max_tokens": 900,
        }

    return {
        "model": GENERIC_MODEL,
        "messages": [
            {"role": "system", "content": system_text},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
        "max_tokens": 900,
    }


def build_auth_header_value(api_key):
    return f"{GENERIC_AUTH_SCHEME} {api_key}" if GENERIC_AUTH_SCHEME else api_key


def call_generic_guided_answer(payload):
    if not GENERIC_API_KEY:
        raise RuntimeError("LLM_API_KEY is not set")
    if not GENERIC_API_URL:
        raise RuntimeError("LLM_API_URL is not set")

    request = Request(
        GENERIC_API_URL,
        data=json.dumps(build_generic_request_body(payload)).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            GENERIC_AUTH_HEADER: build_auth_header_value(GENERIC_API_KEY),
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))

    answer = extract_kakao_text(data)
    if answer:
        return answer.strip()
    raise RuntimeError("No text returned from generic LLM API response")


def call_kakao_guided_answer(payload):
    api_key = os.getenv("KAKAO_API_KEY") or os.getenv("KAKAO_REST_API_KEY")
    if not api_key:
        raise RuntimeError("KAKAO_API_KEY or KAKAO_REST_API_KEY is not set")
    if not KAKAO_API_URL:
        raise RuntimeError(
            "KAKAO_API_URL is not set. Kakao KoGPT/Karlo public generation APIs ended on 2024-09-30, "
            "so this project needs the Kakao or Kakao-compatible service endpoint to call."
        )

    request = Request(
        KAKAO_API_URL,
        data=json.dumps(build_kakao_request_body(payload)).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"{KAKAO_AUTH_SCHEME} {api_key}",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))

    answer = extract_kakao_text(data)
    if answer:
        return answer.strip()
    raise RuntimeError("No text returned from Kakao API response")


def call_guided_answer(payload):
    provider = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    openai_key = os.getenv("OPENAI_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    kakao_key = os.getenv("KAKAO_API_KEY") or os.getenv("KAKAO_REST_API_KEY")
    generic_key = GENERIC_API_KEY

    if provider in ("generic", "custom", "api"):
        return call_generic_guided_answer(payload), "generic", GENERIC_MODEL
    if provider == "openai":
        return call_openai_guided_answer(payload), "openai", DEFAULT_MODEL
    if provider == "gemini":
        try:
            answer, model = call_gemini_guided_answer(payload)
            return answer, "gemini", model
        except HTTPError as exc:
            if exc.code == 429:
                return build_fallback_guided_answer(payload), "gemini-fallback", "local-template"
            raise
    if provider == "kakao":
        return call_kakao_guided_answer(payload), "kakao", DEFAULT_KAKAO_MODEL

    if openai_key:
        return call_openai_guided_answer(payload), "openai", DEFAULT_MODEL
    if gemini_key:
        try:
            answer, model = call_gemini_guided_answer(payload)
            return answer, "gemini", model
        except HTTPError as exc:
            if exc.code == 429:
                return build_fallback_guided_answer(payload), "gemini-fallback", "local-template"
            raise
    if kakao_key:
        return call_kakao_guided_answer(payload), "kakao", DEFAULT_KAKAO_MODEL
    if generic_key:
        return call_generic_guided_answer(payload), "generic", GENERIC_MODEL

    raise RuntimeError("No supported API key found. Set LLM_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY, or KAKAO_API_KEY.")


class DashboardHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/guided-answer":
            self.respond_json(
                {
                    "ok": True,
                    "service": "guided-answer",
                    "provider_mode": os.getenv("LLM_PROVIDER") or "auto",
                    "has_openai_key": bool(os.getenv("OPENAI_API_KEY")),
                    "has_gemini_key": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
                    "has_kakao_key": bool(os.getenv("KAKAO_API_KEY") or os.getenv("KAKAO_REST_API_KEY")),
                    "has_kakao_api_url": bool(KAKAO_API_URL),
                    "has_generic_key": bool(GENERIC_API_KEY),
                    "has_generic_api_url": bool(GENERIC_API_URL),
                    "generic_model": GENERIC_MODEL,
                    "generic_api_format": GENERIC_API_FORMAT,
                    "generic_auth_header": GENERIC_AUTH_HEADER,
                    "kakao_model": DEFAULT_KAKAO_MODEL,
                    "kakao_api_format": KAKAO_API_FORMAT,
                    "kakao_auth_scheme": KAKAO_AUTH_SCHEME,
                }
            )
            return
        super().do_GET()

    def do_POST(self):
        if self.path != "/api/guided-answer":
            self.send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            answer, provider, model = call_guided_answer(payload)
            print(f"[guided-answer] provider={provider} model={model} question={payload.get('question')!r}")
            print(f"[guided-answer] answer-length={len(answer)} answer-preview={answer[:300]!r}")
            self.respond_json({"ok": True, "answer": answer, "provider": provider, "model": model})
        except RuntimeError as exc:
            print(f"[guided-answer] runtime-error: {exc}")
            self.respond_json({"ok": False, "error": str(exc)}, status=HTTPStatus.SERVICE_UNAVAILABLE)
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            print(f"[guided-answer] upstream-http-error code={exc.code} detail={detail}")
            self.respond_json(
                {"ok": False, "error": f"Upstream API error {exc.code}", "detail": detail},
                status=HTTPStatus.BAD_GATEWAY,
            )
        except URLError as exc:
            print(f"[guided-answer] network-error: {exc.reason}")
            self.respond_json(
                {"ok": False, "error": f"Network error: {exc.reason}"},
                status=HTTPStatus.BAD_GATEWAY,
            )
        except Exception as exc:
            print(f"[guided-answer] unexpected-error: {exc}")
            self.respond_json(
                {"ok": False, "error": f"Unexpected server error: {exc}"},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def respond_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    handler = partial(DashboardHandler, directory=str(ROOT))
    server = ThreadingHTTPServer((HOST, PORT), handler)
    print(f"Serving dashboard at http://{HOST}:{PORT}/dashboard/index_llm_recommend.html")
    print(
        "Detected keys:",
        {
            "OPENAI_API_KEY": bool(os.getenv("OPENAI_API_KEY")),
            "GEMINI_API_KEY": bool(os.getenv("GEMINI_API_KEY")),
            "GOOGLE_API_KEY": bool(os.getenv("GOOGLE_API_KEY")),
            "KAKAO_API_KEY": bool(os.getenv("KAKAO_API_KEY") or os.getenv("KAKAO_REST_API_KEY")),
            "LLM_PROVIDER": os.getenv("LLM_PROVIDER") or "auto",
            "GEMINI_MODEL": DEFAULT_GEMINI_MODEL,
            "GEMINI_FALLBACK_MODELS": DEFAULT_GEMINI_FALLBACK_MODELS,
            "KAKAO_MODEL": DEFAULT_KAKAO_MODEL,
            "KAKAO_API_URL": bool(KAKAO_API_URL),
            "KAKAO_AUTH_SCHEME": KAKAO_AUTH_SCHEME,
            "KAKAO_API_FORMAT": KAKAO_API_FORMAT,
            "LLM_API_KEY": bool(GENERIC_API_KEY),
            "LLM_API_URL": bool(GENERIC_API_URL),
            "LLM_MODEL": GENERIC_MODEL,
            "LLM_API_FORMAT": GENERIC_API_FORMAT,
        },
    )
    print("Set LLM_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY, or KAKAO_API_KEY to enable guided answers.")
    server.serve_forever()


if __name__ == "__main__":
    main()
