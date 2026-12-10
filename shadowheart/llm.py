"""Cliente minimo para qualquer servidor compativel com a API da OpenAI
(servidor local do Bionic/LM Studio, llama.cpp llama-server, etc.)."""
import base64
import http.client
import io
import json
import re
import urllib.error
import urllib.request

from PIL import Image

THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


class LLMError(RuntimeError):
    pass


def _request(url: str, api_key: str, payload: dict | None, timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        raise LLMError(f"HTTP {exc.code} em {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"Sem conexao com {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise LLMError(f"Tempo esgotado ({timeout:.0f}s) em {url}") from exc
    except (http.client.HTTPException, OSError) as exc:  # ex.: conexao derrubada pelo servidor
        raise LLMError(f"Conexao interrompida com {url}: {exc}") from exc
    except ValueError as exc:  # JSON invalido ou texto que nao e UTF-8
        raise LLMError(f"Resposta invalida de {url}: {exc}") from exc


def list_models(cfg: dict) -> list[str]:
    data = _request(cfg["base_url"].rstrip("/") + "/models", cfg.get("api_key", ""), None, 10)
    return [m.get("id", "") for m in data.get("data", [])]


def resolve_model(cfg: dict) -> str:
    if cfg.get("model") and cfg["model"] != "auto":
        return cfg["model"]
    models = list_models(cfg)
    if not models:
        raise LLMError("O servidor nao listou nenhum modelo.")
    match = (cfg.get("model_match") or "").lower()
    for mid in models:
        if match and match in mid.lower():
            return mid
    return models[0]


def image_to_data_url(img: Image.Image, max_side: int) -> str:
    img = img.convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def initial_messages(prompts: dict, img: Image.Image, max_side: int) -> list[dict]:
    """Comeco da conversa de um print: prompt do sistema + print."""
    messages = []
    if prompts.get("system"):
        messages.append({"role": "system", "content": prompts["system"]})
    messages.append({
        "role": "user",
        "content": [
            {"type": "text", "text": prompts.get("user") or "Responda ao que aparece neste print."},
            {"type": "image_url", "image_url": {"url": image_to_data_url(img, max_side)}},
        ],
    })
    return messages


def followup_message(prompts: dict, question: str) -> dict:
    template = prompts.get("followup") or "{pergunta}"
    return {"role": "user", "content": template.replace("{pergunta}", question)}


def ask_about_image(cfg: dict, prompts: dict, img: Image.Image, model: str, max_side: int) -> tuple[str, dict]:
    """Envia o print e devolve (texto da resposta, uso de tokens)."""
    return chat(cfg, initial_messages(prompts, img, max_side), model)


def chat(cfg: dict, messages: list[dict], model: str) -> tuple[str, dict]:
    """Envia a conversa inteira e devolve (texto da resposta, uso de tokens)."""
    payload = {
        "model": model,
        "messages": messages,
        "temperature": cfg.get("temperature", 0.2),
        "max_tokens": cfg.get("max_tokens", 4096),
        "stream": False,
    }
    if cfg.get("disable_thinking"):
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    data = _request(cfg["base_url"].rstrip("/") + "/chat/completions", cfg.get("api_key", ""),
                    payload, float(cfg.get("timeout_seconds", 300)))
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise LLMError(f"Resposta inesperada do servidor: {str(data)[:300]}") from exc
    text = THINK_RE.sub("", msg.get("content") or "").strip()
    if not text:
        finish = data["choices"][0].get("finish_reason")
        raise LLMError(f"O modelo nao devolveu texto (finish_reason={finish}). "
                       "Se for 'length', aumente max_tokens em settings.json.")
    return text, data.get("usage") or {}
