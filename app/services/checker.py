from app.services.scraper import scrape_page
from app.services.llm import call_ollama, extract_json


PROMPT = """You are a regulatory compliance analyst checking a company's webpage for violations.

IMPORTANT CONTEXT:
- The POLICY defines rules that fintech platforms must follow.
- The WEBPAGE is from a fintech platform that must comply with these rules.
- A fintech platform is NOT a bank — it partners with banks to offer financial services.

################ POLICY RULES ################
{policy_text}
##############################################

Based on the policy above, here are the specific rules to check:

RULE 1 - PROHIBITED MARKETING TERMS:
These terms must NOT appear in marketing copy describing the platform's own products:
  ✗ "bank account" → should say "financial account"
  ✗ "banking" (as a product/service name) → should say "financial services"
  ✗ "checking account" → should say "financial account"
  ✗ "savings account" → should say "financial account"
  ✗ "deposits" → should say "funds"
  ✗ "withdrawal" → should say "transfer"
  ✗ "banking product/platform" → should say "financial product/platform"
NOTE: The word "banking" in a DISCLOSURE like "Banking services provided by [Bank]" is ACCEPTABLE and NOT a violation.

RULE 2 - PLATFORM IDENTITY:
  ✗ Must NOT imply the platform IS a bank
  ✓ Having a disclosure like "X is a fintech company, not a bank" is COMPLIANT — do NOT flag it

RULE 3 - FDIC INSURANCE:
  ✗ Must NOT say "FDIC insured" without naming the partner bank
  ✗ Must NOT say "FDIC insured accounts" — should say "eligible for FDIC pass-through insurance"
  ✓ Saying "eligible for FDIC pass-through insurance" IS compliant
  ✓ Naming partner banks with "Member FDIC" IS compliant

RULE 4 - YIELD vs INTEREST:
  ✗ Must NOT use "interest" or "APY" for returns on stored funds
  ✓ Using "yield" IS the CORRECT term — do NOT flag "yield" as a violation
  ✓ "cashback" and "cash back" are separate from yield — do NOT flag cashback

RULE 5 - REQUIRED DISCLOSURES:
  ✗ Page should disclose that the platform is not a bank
  ✗ Page should name partner bank(s)
  ✓ If these disclosures exist, they are COMPLIANT — do NOT flag them as violations

CRITICAL INSTRUCTIONS:
- ONLY analyze text from the WEBPAGE section below
- NEVER quote text from the POLICY section as a finding
- NEVER list "Terms to Avoid" from the policy as findings
- Proper disclosures are COMPLIANT, not violations — DO NOT flag them
- Using "yield" is CORRECT — DO NOT flag it as a violation
- "cashback" is NOT the same as "interest" — DO NOT flag cashback
- The "text_snippet" must be an EXACT quote from the WEBPAGE below
- Focus on headlines, product descriptions, marketing copy — not footer disclosures

################ WEBPAGE CONTENT ################
Source: {target_url}

{target_text}
#################################################

Find ONLY clear violations. Respond with ONLY this JSON:
{{
  "findings": [
    {{
      "rule_violated": "Rule X - short description",
      "severity": "high | medium | low",
      "text_snippet": "exact text from WEBPAGE section above",
      "explanation": "why this violates the policy",
      "suggestion": "replacement text"
    }}
  ],
  "summary": "one paragraph assessment"
}}"""


async def run_compliance_check(policy_url: str, target_url: str, on_status=None) -> dict:
    print("\n" + "=" * 60)
    print("COMPLIANCE CHECK START")
    print(f"  Policy: {policy_url}")
    print(f"  Target: {target_url}")
    print("=" * 60)

    # ── Scrape policy ───────────────────────────────────────────────────
    print("\n>>> STEP 1/3: Scraping policy page...")
    if on_status:
        await on_status("scraping_policy")
    raw_policy = await scrape_page(policy_url)

    if len(raw_policy) < 100:
        return _error_result(
            policy_url, target_url, raw_policy, "",
            f"Policy page too short ({len(raw_policy)} chars)."
        )

    # Clean policy: strip navigation noise
    policy_text = _clean_policy_text(raw_policy)
    print(f"[CHECKER] Policy cleaned: {len(raw_policy)} → {len(policy_text)} chars")

    # ── Scrape target ───────────────────────────────────────────────────
    print("\n>>> STEP 2/3: Scraping target page...")
    if on_status:
        await on_status("scraping_target")
    target_text = await scrape_page(target_url)

    if len(target_text) < 100:
        return _error_result(
            policy_url, target_url, policy_text, target_text,
            f"Target page too short ({len(target_text)} chars). Content: '{target_text[:200]}'"
        )

    # ── Analyze ─────────────────────────────────────────────────────────
    print("\n>>> STEP 3/3: Analyzing with LLM...")
    if on_status:
        await on_status("analyzing")

    chunks = chunk_text(target_text, max_size=3000)
    print(f"[CHECKER] Split into {len(chunks)} chunk(s)")

    all_findings = []
    summaries = []

    for i, chunk in enumerate(chunks):
        print(f"\n[CHECKER] Chunk {i+1}/{len(chunks)} ({len(chunk)} chars)")

        prompt = PROMPT.format(
            policy_text=policy_text,
            target_url=target_url,
            target_text=chunk,
        )

        raw = await call_ollama(prompt)

        try:
            data = extract_json(raw)
            findings = data.get("findings", [])
            summary = data.get("summary", "")

            for f in findings:
                print(f"  [RAW] {f.get('severity','?').upper()}: "
                      f"{f.get('rule_violated','?')} | "
                      f"'{f.get('text_snippet','')[:70]}'")

            all_findings.extend(findings)
            if summary:
                summaries.append(summary)
        except ValueError as e:
            print(f"[CHECKER] JSON parse failed chunk {i+1}: {e}")

    # ── Post-process ────────────────────────────────────────────────────
    print(f"\n[POST-PROCESS] Raw findings: {len(all_findings)}")

    filtered = _filter_findings(all_findings, target_text, policy_text)
    print(f"[POST-PROCESS] After filtering: {len(filtered)}")

    deduped = deduplicate(filtered)
    print(f"[POST-PROCESS] After dedup: {len(deduped)}")

    verified_count = sum(1 for f in deduped if f.get("verified"))

    result = {
        "policy_url": policy_url,
        "target_url": target_url,
        "policy_content_length": len(policy_text),
        "target_content_length": len(target_text),
        "scraping_successful": True,
        "total_findings": len(deduped),
        "verified_findings": verified_count,
        "findings": deduped,
        "summary": " ".join(summaries) if summaries else "Analysis complete.",
    }

    print(f"\n{'='*60}")
    print(f"DONE — {len(deduped)} findings ({verified_count} verified)")
    print(f"{'='*60}")

    for i, f in enumerate(deduped):
        v = "✓" if f.get("verified") else "✗"
        print(f"\n  [{v}] Finding {i+1}: {f.get('rule_violated')}")
        print(f"      Severity: {f.get('severity')}")
        print(f"      Snippet: \"{f.get('text_snippet', '')[:100]}\"")
        print(f"      Why: {f.get('explanation', '')[:150]}")

    return result


# ── Filtering pipeline ──────────────────────────────────────────────────────

def _filter_findings(findings: list[dict], target_text: str, policy_text: str) -> list[dict]:
    """Multi-step filtering to remove LLM hallucinations and false positives."""
    target_norm = _normalize(target_text)
    policy_norm = _normalize(policy_text)
    result = []

    for f in findings:
        snippet = f.get("text_snippet", "").strip()
        explanation = f.get("explanation", "").lower()
        rule = f.get("rule_violated", "").lower()

        # 1. Skip empty snippets
        if not snippet or len(snippet) < 3:
            print(f"  [DROP] Empty/tiny snippet")
            continue

        # 2. Skip if snippet contains prompt artifacts
        if _is_prompt_echo(snippet):
            print(f"  [DROP] Prompt echo: '{snippet[:60]}'")
            continue

        # 3. Skip if snippet is from policy text, not target page
        snippet_norm = _normalize(snippet)
        if len(snippet_norm) > 15 and snippet_norm in policy_norm and snippet_norm not in target_norm:
            print(f"  [DROP] Policy quote, not in target: '{snippet[:60]}'")
            continue

        # 4. Skip if LLM says it's compliant/proper disclosure
        if _is_false_positive(explanation):
            print(f"  [DROP] LLM says compliant: '{snippet[:60]}'")
            continue

        # 5. Skip if flagging "yield" as wrong (yield is CORRECT)
        if "yield" in snippet.lower() and _yield_false_positive(explanation):
            print(f"  [DROP] Yield false positive: '{snippet[:60]}'")
            continue

        # 6. Skip if flagging "cashback"/"cash back" as interest
        if ("cashback" in snippet.lower() or "cash back" in snippet.lower()):
            if "interest" in explanation or "yield" in explanation:
                print(f"  [DROP] Cashback != interest: '{snippet[:60]}'")
                continue

        # 7. Verify snippet exists in target text
        f["verified"] = _verify_snippet(snippet_norm, target_norm)

        if not f["verified"]:
            print(f"  [DROP] Not found in target: '{snippet[:60]}'")
            continue

        result.append(f)

    return result


def _is_prompt_echo(snippet: str) -> bool:
    """Detect if snippet is from our prompt instructions, not the webpage."""
    indicators = [
        "→",                    # From rule format
        "use \"financial",      # From our suggestions
        "should say",           # From our instructions
        "[your brand]",         # From policy template
        "[partner bank]",       # From policy template
        "[bank partner]",       # From policy template
        "[platform]",           # From policy template
    ]
    lower = snippet.lower()
    return any(ind in lower for ind in indicators)


def _is_false_positive(explanation: str) -> bool:
    """Detect if the LLM's own explanation says the finding is actually compliant."""
    compliant_phrases = [
        "proper disclosure",
        "is a proper",
        "is compliant",
        "is acceptable",
        "correctly discloses",
        "appropriately discloses",
        "this is not a violation",
        "not a violation",
        "is the correct term",
        "correctly uses",
    ]
    return any(phrase in explanation for phrase in compliant_phrases)


def _yield_false_positive(explanation: str) -> bool:
    """Detect if LLM incorrectly flags 'yield' as a violation."""
    # "yield" is the CORRECT term. LLM sometimes says
    # "uses yield instead of interest which is not allowed" — backwards.
    bad_patterns = [
        "yield instead of interest",
        "uses the term 'yield'",
        'uses the term "yield"',
        "yield is not allowed",
        "should use interest",
    ]
    return any(p in explanation for p in bad_patterns)


def _verify_snippet(snippet_norm: str, target_norm: str) -> bool:
    """Fuzzy verification: check if snippet exists in target text."""
    # Exact match
    if snippet_norm in target_norm:
        return True

    # Word-window match: check 3-word sliding windows
    words = snippet_norm.split()
    if len(words) >= 3:
        for start in range(len(words) - 2):
            window = " ".join(words[start:start + 3])
            if len(window) > 8 and window in target_norm:
                return True

    # Single important word match (for short snippets like "Banking")
    if len(words) == 1 and len(snippet_norm) > 4:
        return snippet_norm in target_norm

    return False


# ── Policy text cleanup ─────────────────────────────────────────────────────

def _clean_policy_text(raw: str) -> str:
    """
    Strip Stripe doc navigation/sidebar noise.
    Keep only the actual policy content.
    """
    lines = raw.split("\n")
    cleaned = []
    started = False

    # Skip until we hit the actual content
    skip_patterns = [
        "skip to content", "create account", "sign in", "search",
        "ask ai", "get started", "payments", "revenue",
        "platforms and marketplaces", "money management",
        "developer resources", "apis & sdks", "help",
        "overview", "use for your business", "financial accounts",
        "cards", "instant currency", "global payouts", "capital",
        "embed in your platform", "eligibility requirements",
        "onboarding users", "managing fraud", "marketing and compliance",
        "regulatory receipts", "handling complaints", "sample integrations",
        "set up financial accounts", "webhooks", "work with cards",
        "account management", "accounts structure", "working with",
        "moving money", "payouts and top-ups", "money movement",
        "bank partners", "fifth third bank", "issuing cards",
        "capital for platforms", "india", "english (united states)",
        "ask about this page", "copy for llm", "view as markdown",
    ]

    for line in lines:
        lower = line.strip().lower()

        # Start capturing after the real content begins
        if not started:
            if "many states have statutory" in lower or "create precise messaging" in lower:
                started = True
                cleaned.append(line.strip())
            continue

        # Stop at footer-like content
        if lower.startswith("was this page helpful") or lower.startswith("need help"):
            break

        # Skip empty or very short navigation items
        if len(lower) < 3:
            continue

        cleaned.append(line.strip())

    result = "\n".join(cleaned)

    # Fallback: if cleaning was too aggressive, return original
    if len(result) < 500:
        print(f"[CHECKER] Policy cleanup too aggressive, using raw text")
        return raw

    return result


# ── Utilities ────────────────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    """Normalize for fuzzy matching."""
    import re
    text = text.lower().strip()
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    text = re.sub(r'\s+', ' ', text)
    return text


def _error_result(policy_url, target_url, policy_text, target_text, error_msg):
    print(f"\n[CHECKER] ERROR: {error_msg}")
    return {
        "policy_url": policy_url,
        "target_url": target_url,
        "policy_content_length": len(policy_text),
        "target_content_length": len(target_text),
        "scraping_successful": False,
        "total_findings": 0,
        "verified_findings": 0,
        "findings": [],
        "summary": f"ERROR: {error_msg}",
        "error": error_msg,
    }


def chunk_text(text: str, max_size: int = 3000) -> list[str]:
    if len(text) <= max_size:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        end = start + max_size
        piece = text[start:end]
        if end < len(text):
            nl = piece.rfind("\n")
            if nl > max_size // 2:
                end = start + nl
                piece = text[start:end]
        chunks.append(piece.strip())
        start = end
    return chunks


def deduplicate(findings: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for f in findings:
        snippet = _normalize(f.get("text_snippet", ""))
        rule = _normalize(f.get("rule_violated", ""))
        key = f"{rule}|{snippet[:80]}"
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique