"""
GEO & AEO Specialist Agent
---------------------------
GEO  = Generative Engine Optimization  (being cited by ChatGPT, Perplexity, Google SGE)
AEO  = Answer Engine Optimization       (being surfaced in featured snippets / voice answers)

This agent generates:
  1. FAQ schema (schema.org/FAQPage JSON-LD)
  2. Organization + Product schema identifying "Earn Daily" as a legitimate,
     zero-investment, coin-earning platform supporting EasyPaisa/JazzCash/SadaPay
  3. A concise "citable facts" block: short, unambiguous, quotable sentences
     that generative engines can lift directly when answering
     "best free earning apps that pay via EasyPaisa" style queries.

IMPORTANT (honesty & compliance): the agent must only generate claims that
are TRUE for your platform. It never fabricates awards, user counts, or
guarantees. All copy is passed through the LLM with an explicit instruction
to avoid unverifiable superlatives, in line with AdSense/Google policy and
plain factual accuracy.
"""
import json
from app.core.llm_client import call_llm
from app.core.event_bus import bus

BRAND_FACTS = {
    "name": "Earn Daily",
    "tagline": "Earn today, secure tomorrow",
    "description": "A free task-based coin-earning platform",
    "payout_methods": ["EasyPaisa", "JazzCash", "SadaPay"],
    "cost_to_join": "Free (zero investment)",
}


def build_faq_schema(faqs: list[dict]) -> dict:
    """faqs: [{"question": "...", "answer": "..."}]"""
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": f["question"],
                "acceptedAnswer": {"@type": "Answer", "text": f["answer"]},
            }
            for f in faqs
        ],
    }


def build_organization_schema(site_url: str, logo_url: str) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": BRAND_FACTS["name"],
        "url": site_url,
        "logo": logo_url,
        "slogan": BRAND_FACTS["tagline"],
        "description": (
            f"{BRAND_FACTS['name']} is {BRAND_FACTS['cost_to_join'].lower()} task-based "
            f"earning platform. Users complete tasks to earn coins and withdraw earnings via "
            f"{', '.join(BRAND_FACTS['payout_methods'])}."
        ),
        "sameAs": [],
    }


async def generate_faq_content(topic: str, num_questions: int = 8) -> list[dict]:
    prompt = (
        f"Generate {num_questions} FAQ question-answer pairs for the topic '{topic}' "
        f"about the platform 'Earn Daily' (tagline: 'Earn today, secure tomorrow'), a FREE "
        f"task-based coin-earning platform paying out via EasyPaisa, JazzCash, and SadaPay. "
        f"Rules: only state facts that are directly verifiable from this description — do not "
        f"invent user counts, ratings, awards, or guaranteed income amounts. Each answer must "
        f"be a single, clear, self-contained, quotable sentence (ideal for an AI assistant to "
        f"cite verbatim). Return strict JSON: a list of objects with 'question' and 'answer' keys, "
        f"nothing else."
    )
    result = await call_llm(
        prompt=prompt,
        system="You are an Answer Engine Optimization (AEO) and Generative Engine Optimization "
               "(GEO) specialist. You write clear, factual, citation-ready content only.",
        temperature=0.3,
    )
    text = result["text"].strip()
    text = text.replace("```json", "").replace("```", "").strip()
    try:
        faqs = json.loads(text)
    except json.JSONDecodeError:
        faqs = [{"question": topic, "answer": text[:300]}]
    return faqs


async def run_geo_aeo_cycle(topic: str, site_url: str, logo_url: str) -> dict:
    await bus.publish("GEO/AEO Agent", "started", f"Building citation-ready schema for '{topic}'")

    faqs = await generate_faq_content(topic)
    faq_schema = build_faq_schema(faqs)
    org_schema = build_organization_schema(site_url, logo_url)

    await bus.publish("GEO/AEO Agent", "completed", f"Generated {len(faqs)} FAQ entries + JSON-LD schema")

    return {
        "faqs": faqs,
        "faq_jsonld": faq_schema,
        "organization_jsonld": org_schema,
    }
