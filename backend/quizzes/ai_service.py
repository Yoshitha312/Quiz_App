import json
import logging
from django.conf import settings

logger = logging.getLogger(__name__)

class AIQuizGenerationError(Exception):
    pass

class GroqService:
    def __init__(self):
        self.api_key = settings.GROQ_API_KEY
        self.model = "llama-3.3-70b-versatile"

    def generate_quiz_questions(self, topic, num_questions, difficulty, additional_instructions=""):
        if not self.api_key:
            return self._get_fallback_questions(topic, num_questions, difficulty)
        try:
            from groq import Groq
            client = Groq(api_key=self.api_key)
            prompt = self._build_prompt(topic, num_questions, difficulty, additional_instructions)
            response = client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.7,
                max_tokens=4000,
            )
            text = response.choices[0].message.content
            return self._parse_response(text)
        except AIQuizGenerationError:
            raise
        except Exception as e:
            logger.error(f"Groq API error: {e}")
            raise AIQuizGenerationError(f"AI service error: {str(e)}")

    def _build_prompt(self, topic, num_questions, difficulty, additional_instructions):
        difficulty_desc = {'easy': 'basic introductory level', 'medium': 'intermediate level', 'hard': 'advanced level'}.get(difficulty, 'medium')
        extra = f"\nAdditional: {additional_instructions}" if additional_instructions else ""
        return f"""Generate exactly {num_questions} multiple-choice quiz questions about "{topic}". Difficulty: {difficulty_desc}.{extra}
Return ONLY a valid JSON array, no markdown, no explanation:
[{{"question": "Question?", "options": [{{"text": "Correct", "is_correct": true}},{{"text": "Wrong A", "is_correct": false}},{{"text": "Wrong B", "is_correct": false}},{{"text": "Wrong C", "is_correct": false}}], "explanation": "Brief explanation."}}]
Rules: 4 options each, exactly one is_correct:true, return ONLY the JSON array."""

    def _parse_response(self, text):
        text = text.strip()
        if "```" in text:
            lines = [l for l in text.split('\n') if not l.strip().startswith('```')]
            text = '\n'.join(lines).strip()
        try:
            questions = json.loads(text)
        except json.JSONDecodeError:
            import re
            match = re.search(r'\[.*\]', text, re.DOTALL)
            if match:
                questions = json.loads(match.group())
            else:
                raise AIQuizGenerationError("Could not parse AI response as JSON.")
        if not isinstance(questions, list):
            raise AIQuizGenerationError("AI response is not a list.")
        validated = [q for q in questions if all(k in q for k in ('question','options','explanation')) and len(q['options']) >= 2 and sum(1 for o in q['options'] if o.get('is_correct')) == 1]
        if not validated:
            raise AIQuizGenerationError("No valid questions in AI response.")
        return validated

    def _get_fallback_questions(self, topic, num_questions, difficulty):
        return [{"question": f"Sample Q{i+1} about {topic}?", "options": [{"text": "Correct answer", "is_correct": True},{"text": "Wrong A", "is_correct": False},{"text": "Wrong B", "is_correct": False},{"text": "Wrong C", "is_correct": False}], "explanation": f"Sample explanation {i+1}."} for i in range(num_questions)]

def get_ai_service():
    return GroqService()
