
import json
import os

from google import genai
from google.genai import types
from pydantic import BaseModel, Field


class TranslatedGuidance(BaseModel):
    title: str
    instructions: str
    location_context: str | None = None
    adab: str | None = None
    safety_notes: str | None = None
    dua_meaning_ur: str | None = None


class GuidanceTranslationService:

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is missing")

        self.client = genai.Client(api_key=api_key)
        self.model = os.getenv(
            "GEMINI_MODEL", "gemini-2.5-flash"
        )

    def translate_step(self, step: dict) -> dict:
        """
        Translate explanatory fields only.
        Preserve IDs, timestamps, source references,
        and the existing dua exactly.
        """

        fields_to_translate = {
            key: step.get(key)
            for key in (
                "title",
                "instructions",
                "location_context",
                "adab",
                "safety_notes",
            )
        }

        prompt = (
            "Translate the following Hajj/Umrah guidance "
            "from English into natural, clear Urdu.\n"
            "Preserve the original meaning and ordering.\n"
            "Do not add, remove, or change religious rulings.\n"
            "Do not invent duas, Quran verses, hadith, "
            "or scholarly references.\n"
            "Keep established Islamic terms understandable.\n"
            "If any source text is unclear, do not guess.\n"
            "Return Urdu script, not Roman Urdu.\n\n"
            "Source data:\n"
            + json.dumps(
                fields_to_translate,
                ensure_ascii=False,
            )
        )

        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TranslatedGuidance,
                temperature=0,
            ),
        )

        if not response.text:
            raise RuntimeError("Gemini returned empty guidance")

        translated = TranslatedGuidance.model_validate_json(
            response.text
        )

        result = step.copy()

        for field in (
            "title",
            "instructions",
            "location_context",
            "adab",
            "safety_notes",
        ):
            original = step.get(field)
            translation = getattr(translated, field)

            if original and not translation:
                raise ValueError(
                    f"Translation missing field: {field}"
                )

            result[field] = (
                translation if original else original
            )

        # Preserve the original dua and its source status.
        result["dua"] = step.get("dua")
        result["source_reference"] = step.get(
            "source_reference"
        )

        return result

    def translate_steps(
        self,
        steps: list[dict],
        language: str,
    ) -> list[dict]:
        if language == "en":
            return steps

        if language != "ur":
            raise ValueError("Unsupported language")

        return [
            self.translate_step(step)
            for step in steps
        ]
