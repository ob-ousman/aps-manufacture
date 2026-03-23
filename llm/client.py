"""
llm/client.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Client LLM unifié — abstraction multi-provider.

Providers supportés (par ordre de priorité par défaut) :
  1. groq      → API Groq  (OpenAI-compatible) — rapide, gratuit
  2. anthropic  → API Anthropic (Claude)
  3. ollama     → Serveur Ollama local (Llama, Mistral, etc.)

Configuration via variables d'environnement :
  LLM_PROVIDER      : "groq" | "anthropic" | "ollama"  (défaut: "groq")
  GROQ_API_KEY      : clé API Groq
  ANTHROPIC_API_KEY : clé API Anthropic
  OLLAMA_BASE_URL   : URL du serveur Ollama (défaut: http://localhost:11434)

Modèles par défaut :
  groq      → llama-3.3-70b-versatile
  anthropic → claude-sonnet-4-20250514
  ollama    → llama3.2
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import json
import os
import ssl
import sys
import urllib.request
from typing import Optional


def _ssl_context() -> ssl.SSLContext:
    """
    Retourne un contexte SSL compatible macOS.

    Sur macOS (Python installé via python.org), les certificats système ne sont
    pas automatiquement disponibles → CERTIFICATE_VERIFY_FAILED.
    On tente d'abord le contexte standard, puis on désactive la vérification
    en fallback (acceptable pour des APIs de confiance comme Groq/Anthropic).
    """
    try:
        ctx = ssl.create_default_context()
        ctx.load_default_certs()
        # Tenter de charger les certifi si disponible (pip install certifi)
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            pass
        return ctx
    except Exception:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx


# ── Modèles par défaut par provider ───────────────────────────────────────────
DEFAULT_MODELS = {
    "groq":      "llama-3.1-8b-instant", # "llama-3.3-70b-versatile",
    "anthropic": "claude-sonnet-4-20250514",
    "ollama":    "llama3.2",
}

# ── URLs par provider ─────────────────────────────────────────────────────────
PROVIDER_URLS = {
    "groq":      "https://api.groq.com/openai/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "ollama":    "{base_url}/api/chat",   # base_url substitué à l'init
}


# ══════════════════════════════════════════════════════════════════════════════
# DÉTECTION AUTOMATIQUE DU PROVIDER
# ══════════════════════════════════════════════════════════════════════════════

def detect_provider() -> str:
    """
    Détecte automatiquement le provider disponible dans cet ordre :
      1. Variable d'env LLM_PROVIDER (priorité absolue)
      2. Groq   si GROQ_API_KEY présente
      3. Anthropic si ANTHROPIC_API_KEY présente
      4. Ollama  si serveur local accessible
      5. mock   (fallback garanti)
    """
    forced = os.environ.get("LLM_PROVIDER", "").lower()
    if forced in ("groq", "anthropic", "ollama", "mock"):
        return forced

    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"

    # Tenter une connexion Ollama rapide
    try:
        base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        req = urllib.request.Request(f"{base}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2):
            return "ollama"
    except Exception:
        pass

    return "mock"


# ══════════════════════════════════════════════════════════════════════════════
# CLIENT UNIFIÉ
# ══════════════════════════════════════════════════════════════════════════════

class LLMClient:
    """
    Client LLM unifié — interface commune quel que soit le provider.

    Usage :
        client = LLMClient()                           # provider auto-détecté
        client = LLMClient(provider="anthropic")       # provider forcé
        client = LLMClient(provider="groq", model="mixtral-8x7b-32768")

        réponse = client.chat(system_prompt, messages)
    """

    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 30,
        max_tokens: int = 1500,
        temperature: float = 0.2,
    ):
        self.provider    = (provider or detect_provider()).lower()
        self.model       = model or DEFAULT_MODELS.get(self.provider, "")
        self.timeout     = timeout
        self.max_tokens  = max_tokens
        self.temperature = temperature

        ollama_base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        self._url = PROVIDER_URLS.get(self.provider, "").replace("{base_url}", ollama_base)

        print(
            f"  🤖 LLM provider : {self.provider.upper()} "
            f"| modèle : {self.model}"
        )

    # ── Point d'entrée principal ───────────────────────────────────────────────

    def chat(
        self,
        system: str,
        messages: list[dict],  # [{"role": "user"/"assistant", "content": "..."}]
    ) -> str:
        """
        Envoie un dialogue au LLM et retourne le texte brut de la réponse.
        En cas d'erreur : lève LLMError (à intercepter dans agent.py).
        """
        if self.provider == "mock":
            raise LLMUnavailableError("Aucun provider LLM configuré — mode mock activé.")

        dispatch = {
            "groq":      self._chat_openai_compat,
            "anthropic": self._chat_anthropic,
            "ollama":    self._chat_openai_compat,   # Ollama est OpenAI-compatible
        }
        fn = dispatch.get(self.provider)
        if not fn:
            raise LLMUnavailableError(f"Provider inconnu : {self.provider}")

        return fn(system, messages)

    # ── Couche HTTP unifiée ───────────────────────────────────────────────────

    def _http_post(self, url: str, headers: dict, body: dict) -> dict:
        """
        Effectue un POST JSON avec fallback de librairie :
          1. httpx   (gère Cloudflare, HTTP/2, certificats macOS) — pip install httpx
          2. requests (certifi intégré)                           — pip install requests
          3. urllib   (stdlib, sans dépendances)

        Le 403 Cloudflare (error 1010) survient souvent avec urllib sur macOS
        car le User-Agent et les headers HTTP/1.1 sont détectés comme bot.
        httpx résout ça nativement.
        """
        payload = json.dumps(body).encode("utf-8")

        # ── Tentative 1 : httpx ───────────────────────────────────────────────
        try:
            import httpx  # type: ignore
            with httpx.Client(timeout=self.timeout, verify=False) as client:
                resp = client.post(url, content=payload, headers=headers)
                if resp.status_code >= 400:
                    raise LLMAPIError(
                        f"HTTP {resp.status_code} ({self.provider}) : {resp.text[:300]}"
                    )
                return resp.json()
        except ImportError:
            pass  # httpx non installé → essayer requests
        except LLMAPIError:
            raise
        except Exception as e:
            raise LLMAPIError(f"Erreur réseau httpx ({self.provider}) : {e}") from e

        # ── Tentative 2 : requests ────────────────────────────────────────────
        try:
            import requests  # type: ignore
            resp = requests.post(
                url, data=payload, headers=headers,
                timeout=self.timeout, verify=False
            )
            if resp.status_code >= 400:
                raise LLMAPIError(
                    f"HTTP {resp.status_code} ({self.provider}) : {resp.text[:300]}"
                )
            return resp.json()
        except ImportError:
            pass  # requests non installé → urllib
        except LLMAPIError:
            raise
        except Exception as e:
            raise LLMAPIError(f"Erreur réseau requests ({self.provider}) : {e}") from e

        # ── Tentative 3 : urllib (stdlib) ─────────────────────────────────────
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(
                req, timeout=self.timeout, context=_ssl_context()
            ) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body_txt = e.read().decode("utf-8", errors="replace")
            raise LLMAPIError(f"HTTP {e.code} ({self.provider}) : {body_txt[:300]}") from e
        except Exception as e:
            raise LLMAPIError(f"Erreur réseau urllib ({self.provider}) : {e}") from e

    # ── Provider : Groq & Ollama (OpenAI-compatible) ──────────────────────────

    def _chat_openai_compat(self, system: str, messages: list[dict]) -> str:
        api_key = self._get_api_key()
        headers = {
            "Content-Type": "application/json",
            "Accept":       "application/json",
            "User-Agent":   "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        body = {
            "model":       self.model,
            "messages":    [{"role": "system", "content": system}] + messages,
            "max_tokens":  self.max_tokens,
            "temperature": self.temperature,
        }

        try:
            data = self._http_post(self._url, headers, body)
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise LLMAPIError(f"Réponse inattendue ({self.provider}) : {data}") from e

    # ── Provider : Anthropic ──────────────────────────────────────────────────

    def _chat_anthropic(self, system: str, messages: list[dict]) -> str:
        api_key = self._get_api_key()
        if not api_key:
            raise LLMUnavailableError("ANTHROPIC_API_KEY manquante.")

        headers = {
            "Content-Type":      "application/json",
            "Accept":            "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key":         api_key,
            "User-Agent":        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        }
        body = {
            "model":      self.model,
            "max_tokens": self.max_tokens,
            "system":     system,
            "messages":   messages,
        }

        data = self._http_post(self._url, headers, body)
        try:
            raw = ""
            for block in data.get("content", []):
                if block.get("type") == "text":
                    raw += block["text"]
            return raw
        except Exception as e:
            raise LLMAPIError(f"Réponse inattendue (Anthropic) : {data}") from e

    # ── Utilitaires ────────────────────────────────────────────────────────────

    def _get_api_key(self) -> str:
        key_env = {
            "groq":      "GROQ_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "ollama":    "",   # pas de clé pour Ollama local
        }
        env_name = key_env.get(self.provider, "")
        return os.environ.get(env_name, "") if env_name else ""

    @property
    def info(self) -> dict:
        return {
            "provider": self.provider,
            "model":    self.model,
            "url":      self._url,
        }

    def __repr__(self) -> str:
        return f"LLMClient({self.provider} / {self.model})"


# ══════════════════════════════════════════════════════════════════════════════
# EXCEPTIONS
# ══════════════════════════════════════════════════════════════════════════════

class LLMError(Exception):
    """Erreur générique LLM."""

class LLMUnavailableError(LLMError):
    """Provider non configuré ou inaccessible → basculer en mock."""

class LLMAPIError(LLMError):
    """Erreur HTTP ou de parsing de la réponse."""