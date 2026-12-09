"""User-facing messages (bilingual: the question's language is unknown at this stage)."""

from app.rag.prompt import CONTACT_EMAIL

UNAVAILABLE = (
    "L'assistant est momentanément indisponible, merci de réessayer plus tard. / "
    "The assistant is temporarily unavailable. Please try again later."
)
CLIENT_RATE_LIMITED = (
    "Vous avez posé beaucoup de questions en peu de temps : merci de réessayer dans un moment. / "
    "You've asked a lot of questions in a short time. Please try again in a little while."
)
GLOBAL_CAP_REACHED = (
    "L'assistant a atteint sa limite quotidienne : réessayez demain ou contactez "
    f"Mohamed Faiez ABID directement ({CONTACT_EMAIL}). / "
    "The assistant has reached its daily limit. Please try again tomorrow or contact "
    f"Mohamed Faiez ABID directly ({CONTACT_EMAIL})."
)
BLOCKED = (
    "Je ne peux pas répondre à cette demande, mais je réponds volontiers à vos questions sur "
    "le parcours professionnel de Mohamed Faiez ABID. / "
    "I can't help with that request, but I'm happy to answer questions about "
    "Mohamed Faiez ABID's professional background."
)
