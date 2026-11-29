"""VacancyMatcher — ИИ-оценка соответствия резюме вакансии (экспериментально).

Опциональная замена локального compute_match_score: LLM оценивает match по
смыслу (навыки/опыт/стек), а не по совпадению ключевых слов. При любом сбое
score_match возвращает None — вызывающий код откатывается на локальный матч.
"""
import logging

from core.ai._base import BaseAIClient
from core.prompts import PromptRepository


class VacancyMatcher(BaseAIClient):
    def __init__(self):
        super().__init__(log_prefix="[AI Match]")
        self.prompt_repo = PromptRepository()

    def score_match(
        self,
        resume_text: str,
        title: str,
        company: str,
        skills: str,
        description: str,
    ) -> dict | None:
        """Оценка соответствия резюме вакансии через LLM.

        Возвращает {"score": int 0-100, "reason": str} или None при любом сбое
        (нет резюме, ошибка сети/таймаут, пустой/невалидный ответ) — это сигнал
        вызывающему откатиться на локальный compute_match_score.
        """
        if not (resume_text or "").strip():
            return None

        system_prompt = self.prompt_repo.get_match_score_instruction()
        user_prompt = (
            f"ВАКАНСИЯ: {title} в компании {company}\n"
            f"КЛЮЧЕВЫЕ НАВЫКИ: {skills}\n"
            f"ОПИСАНИЕ:\n{(description or '')[:3000]}\n\n"
            f"РЕЗЮМЕ КАНДИДАТА:\n{resume_text[:3000]}"
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        try:
            content = self._complete(
                messages,
                self.config.get("llm_temperature_generation"),
                json_mode=True,
                max_tokens=200,
                model=self.analysis_model,
            )
        except Exception as e:
            logging.warning(f"{self._log_prefix} LLM не ответил: {e} — фолбэк на локальный матч")
            return None

        data = self._parse_json_safe(content, fallback={})
        try:
            score = int(data.get("score"))
        except (TypeError, ValueError):
            logging.warning(f"{self._log_prefix} Невалидный score в ответе: {data!r}")
            return None
        if not 0 <= score <= 100:
            logging.warning(f"{self._log_prefix} score вне диапазона: {score}")
            return None

        return {"score": score, "reason": (data.get("reason") or "")[:300]}
