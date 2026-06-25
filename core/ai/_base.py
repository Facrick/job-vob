"""BaseAIClient — общая инициализация и запрос к LLM (Groq/OpenRouter) с ретраями."""
import json
import logging
import os
import re
import time

from core.config import AppConfig
from core.groq_client import make_groq_client


class BaseAIClient:
    """Базовый класс для AI-движков: выбор провайдера, ретраи, фолбэк на резервную модель."""

    def __init__(self, log_prefix: str = "[AI]"):
        self._log_prefix = log_prefix
        self.config = AppConfig()
        openrouter_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
        self.api_key = openrouter_key or groq_key
        if not self.api_key:
            raise ValueError("Не найден API-ключ: задайте OPENROUTER_API_KEY или GROQ_API_KEY в .env")
        self._use_openrouter = bool(openrouter_key)
        self.client = make_groq_client(self.api_key)
        self.model = self.config.get("llm_model")
        self.fallback_model = self.config.get("llm_fallback_model")
        self.analysis_model = self.config.get("llm_analysis_model")
        logging.info(f"{self._log_prefix} Модель: {self.model} (резерв: {self.fallback_model})")

    def _complete(
        self,
        messages: list[dict[str, str]],
        temperature: float,
        *,
        json_mode: bool = True,
        max_tokens: int | None = None,
        max_retries: int = 3,
        model: str | None = None,
    ) -> str:
        """Запрос к LLM с ретраями и фолбэком на резервную модель."""
        if model:
            models = [model]
        else:
            models = [self.model]
            if self.fallback_model and self.fallback_model != self.model:
                models.append(self.fallback_model)

        last_error: Exception | None = None
        for model_name in models:
            for attempt in range(max_retries):
                try:
                    kwargs = dict(
                        messages=messages,
                        model=model_name,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=60,
                    )
                    # OpenRouter: response_format поддерживается не всеми моделями,
                    # передаём только для Groq.
                    if json_mode and not self._use_openrouter:
                        kwargs["response_format"] = {"type": "json_object"}
                    completion = self.client.chat.completions.create(**kwargs)
                    content = completion.choices[0].message.content
                    if not content or not content.strip():
                        raise RuntimeError("Модель вернула пустой ответ")
                    return content
                except Exception as e:
                    last_error = e
                    logging.warning(
                        f"{self._log_prefix} {model_name}: попытка {attempt + 1}/{max_retries} не удалась: {e}"
                    )
                    if attempt < max_retries - 1:
                        time.sleep(2**attempt)
            if len(models) > 1:
                logging.warning(
                    f"{self._log_prefix} Переключаюсь на резервную модель после сбоя {model_name}"
                )

        raise last_error if last_error else RuntimeError("AI: неизвестная ошибка")

    @staticmethod
    def _strip_markdown_fence(content: str) -> str:
        """Снимает ```json ... ``` обёртку, которую модель иногда добавляет вокруг JSON."""
        text = content.strip()
        match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
        return match.group(1) if match else text

    @staticmethod
    def _quote_bare_array_words(content: str) -> str:
        """Оборачивает в кавычки «голые» слова в JSON-массивах (частая ошибка модели).

        Пример брака: ["Docker", ELK, "Kafka", SDLC] → ["Docker", "ELK", "Kafka", "SDLC"]
        """
        return re.sub(r'([,\[]\s*)([A-Za-zА-Яа-яЁё][\w.+-]*)(\s*[,\]])', r'\1"\2"\3', content)

    @staticmethod
    def _strip_trailing_commas(content: str) -> str:
        """Убирает висячие запятые перед ] или } (частый брак модели).

        Пример: ["a", "b",]  →  ["a", "b"]   и   {"x": 1,}  →  {"x": 1}
        """
        return re.sub(r",(\s*[\]}])", r"\1", content)

    @staticmethod
    def _extract_json_object(content: str) -> str | None:
        """Вырезает первый сбалансированный {...}-объект из ответа.

        Лечит «Extra data» (текст/второй объект после JSON) и преамбулу до
        JSON: модель пишет «Вот ответ: {…}» или добавляет пояснение после.
        Баланс скобок считаем с учётом строк и экранирования, чтобы { } внутри
        строковых значений не сбивали счёт.
        """
        start = content.find("{")
        if start == -1:
            return None
        depth = 0
        in_str = False
        escaped = False
        for i in range(start, len(content)):
            ch = content[i]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return content[start:i + 1]
        return None

    @staticmethod
    def _repair_truncated_json(content: str) -> str | None:
        """Достраивает оборванный по лимиту токенов JSON.

        Если ответ обрезан посреди строки/объекта (нет закрывающих "/}/]) —
        закрываем открытую строку, убираем висячую запятую и добираем
        недостающие закрывашки по стеку. Спасает длинные ответы (статьи
        учебника), которые модель не успела дописать.
        """
        start = content.find("{")
        if start == -1:
            return None
        stack: list[str] = []
        in_str = False
        escaped = False
        for ch in content[start:]:
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch in "{[":
                stack.append("}" if ch == "{" else "]")
            elif ch in "}]" and stack:
                stack.pop()
        if not in_str and not stack:
            return None  # ничего достраивать — не усечён
        repaired = content[start:]
        if in_str:
            repaired += '"'  # закрываем оборванную строку
        # Висячая запятая перед добором закрывашек ломала бы JSON.
        repaired = re.sub(r",\s*$", "", repaired.rstrip())
        repaired += "".join(reversed(stack))
        return repaired

    @staticmethod
    def _escape_control_chars_in_strings(content: str) -> str:
        """Экранирует буквальные переносы/табы ВНУТРИ строковых значений.

        Модель часто кладёт настоящий перевод строки в значение (письма,
        многострочный текст), что для JSON невалидно. Идём посимвольно: внутри
        строки (между неэкранированными кавычками) заменяем \\n \\r \\t на их
        экранированные формы, структурные переносы между полями не трогаем.
        """
        out = []
        in_str = False
        escaped = False
        for ch in content:
            if in_str:
                if escaped:
                    out.append(ch)
                    escaped = False
                elif ch == "\\":
                    out.append(ch)
                    escaped = True
                elif ch == '"':
                    out.append(ch)
                    in_str = False
                elif ch == "\n":
                    out.append("\\n")
                elif ch == "\r":
                    out.append("\\r")
                elif ch == "\t":
                    out.append("\\t")
                else:
                    out.append(ch)
            else:
                out.append(ch)
                if ch == '"':
                    in_str = True
        return "".join(out)

    def _parse_json_safe(self, content: str, fallback: dict | None = None) -> dict:
        """Парсит JSON-ответ модели, чиня типичный брак: markdown-обёртку,
        лишний текст вокруг JSON, bare-слова, висячие запятые, буквальные
        переносы строк в значениях. Первый валидный кандидат выигрывает."""
        cleaned = self._strip_markdown_fence(content)
        # Базовые источники: как есть + вырезанный сбалансированный объект
        # (на случай преамбулы/мусора вокруг JSON → «Extra data»).
        bases = [cleaned]
        extracted = self._extract_json_object(cleaned)
        if extracted and extracted != cleaned:
            bases.append(extracted)
        # Усечённый по лимиту токенов ответ: экранируем контрол-символы (в обрыве
        # обычно многострочный текст), затем достраиваем закрывашки.
        repaired = self._repair_truncated_json(
            self._escape_control_chars_in_strings(cleaned)
        )
        if repaired:
            bases.append(repaired)
        # Для каждой базы — кумулятивные починки: запятые, контрол-символы, bare-слова.
        candidates: list[str] = []
        for base in bases:
            candidates.append(base)
            no_commas = self._strip_trailing_commas(base)
            candidates.append(no_commas)
            escaped_ctrl = self._escape_control_chars_in_strings(no_commas)
            candidates.append(escaped_ctrl)
            candidates.append(self._quote_bare_array_words(escaped_ctrl))
        for candidate in candidates:
            try:
                return json.loads(candidate)
            except (json.JSONDecodeError, TypeError):
                continue
        logging.error(
            f"{self._log_prefix} Не удалось распарсить JSON-ответ. Ответ: {content}"
        )
        return dict(fallback) if fallback else {}
