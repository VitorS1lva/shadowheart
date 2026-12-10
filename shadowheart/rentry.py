"""Cliente minimo do rentry.co: publica a resposta da IA numa pagina web.

Usa a API de POST com campos form-urlencoded e o token CSRF do site:
    /api/new          cria a pagina
    /api/edit/<slug>  atualiza (com edit_code); se a pagina nao existir, cria via /api/new
"""
import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request


class RentryError(RuntimeError):
    """Falha na API do rentry.co (HTTP, formato da resposta ou status != 200)."""


def _session(base_url: str, timeout: float) -> tuple[urllib.request.OpenerDirector, str]:
    """Abre o site uma vez para receber o cookie csrftoken, exigido pela API."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        with opener.open(base_url.rstrip("/") + "/", timeout=timeout) as resp:
            resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RentryError(f"sem conexao com {base_url}: {getattr(exc, 'reason', None) or exc}") from exc
    token = next((ck.value for ck in jar if ck.name == "csrftoken"), "")
    if not token:
        raise RentryError(f"{base_url} nao devolveu o cookie csrftoken")
    return opener, token


def _request(base_url: str, path: str, fields: dict[str, str], timeout: float,
             session: tuple[urllib.request.OpenerDirector, str] | None = None) -> dict:
    opener, token = session or _session(base_url, timeout)
    url = base_url.rstrip("/") + path
    data = urllib.parse.urlencode({**fields, "csrfmiddlewaretoken": token}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    req.add_header("Referer", base_url.rstrip("/") + "/")
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise RentryError(f"sem conexao com {url}: {reason}") from exc
    except json.JSONDecodeError as exc:
        raise RentryError(f"resposta inesperada de {url}: {exc}") from exc
    if not isinstance(body, dict):
        raise RentryError(f"resposta inesperada de {url}: {str(body)[:200]}")
    status = str(body.get("status", ""))
    if status and status != "200":
        detail = body.get("errors") or ""  # o rentry diz aqui qual campo foi recusado
        if body.get("captcha_url"):  # bloqueio por senhas erradas: o captcha e resolvido no navegador
            detail = (f"abra {body['captcha_url']} no navegador, resolva o captcha e coloque o codigo "
                      "em rentry.captcha_code no settings.json")
        raise RentryError(f"{status}: {(body.get('content') or '').strip()[:300]}"
                          + (f" ({str(detail)[:300]})" if detail else ""))
    return body


def publish(cfg: dict, text: str) -> str:
    """Publica o texto na pagina do slug e devolve a URL final.

    Usa /api/edit com update_mode=upsert: atualiza mantendo os metadados da
    pagina, ou cria do zero se ela ainda nao existir. Se a API rejeitar o
    upsert, cai em /api/new (cria direto).
    """
    base = cfg.get("base_url") or "https://rentry.co"
    slug = str(cfg.get("slug") or "shadowheart").strip().lower()
    edit_code = str(cfg.get("edit_code") or "").strip()
    if not edit_code:
        # Sem senha, a pagina seria criada com uma senha aleatoria perdida e nunca mais atualizada.
        raise RentryError("defina rentry.edit_code em settings.json (senha para criar e atualizar a pagina)")
    fields: dict[str, str] = {"text": text, "edit_code": edit_code}
    if cfg.get("captcha_code"):  # codigo do captcha, so quando o rentry bloqueou a pagina
        fields["captcha_code"] = str(cfg["captcha_code"]).strip()
    timeout = float(cfg.get("timeout_seconds", 15))
    session = _session(base, timeout)

    try:
        _request(base, f"/api/edit/{slug}", fields, timeout, session)
    except RentryError as exc:
        # A pagina ainda nao existe: cria com a mesma senha, para as proximas edicoes funcionarem.
        try:
            _request(base, "/api/new", {**fields, "url": slug}, timeout, session)
        except RentryError as new_exc:
            raise RentryError(f"edit: {exc} | new: {new_exc}") from exc
    return f"{base.rstrip('/')}/{slug}"


def fetch(cfg: dict) -> str:
    """Lê o texto atual da pagina (para conferir que publicou)."""
    base = cfg.get("base_url") or "https://rentry.co"
    slug = str(cfg.get("slug") or "shadowheart").strip().lower()
    fields: dict[str, str] = {}
    if cfg.get("edit_code"):
        fields["edit_code"] = cfg["edit_code"]
    data = _request(base, f"/api/fetch/{slug}", fields, float(cfg.get("timeout_seconds", 15)))
    content = data.get("content") or ""
    if isinstance(content, dict):  # alguns endpoints devolvem o texto num objeto
        return str(content.get("text") or "")
    return str(content)
