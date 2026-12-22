from langchain_google_genai import ChatGoogleGenerativeAI
from .config import settings

# Single place to pick the chat model (Gemini free tier).
CHAT_MODEL = "gemini-3.5-flash-lite"

def get_llm(temperature: float = 0):  # temperature kept for call-site compat; model ignores it
    return ChatGoogleGenerativeAI(
        model=CHAT_MODEL,
        google_api_key=settings.GOOGLE_API_KEY.get_secret_value(),
    )
