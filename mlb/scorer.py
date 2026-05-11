"""
Score predictions using Claude Haiku.
Returns a confidence score (1-10) and a short rationale.
"""
import os
import json
import logging

log = logging.getLogger(__name__)


def score_prediction(pitcher_name: str, team: str, opponent: str,
                     predicted_ks: float, book_line: float, features: dict) -> tuple:
    """
    Returns (score: int, rationale: str).
    Degrades gracefully (returns 5, 'N/A') if API key missing or call fails.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return 5, "Anthropic API key not configured"

    edge = round(predicted_ks - book_line, 1) if book_line is not None else None
    bet_direction = None
    if edge is not None:
        bet_direction = "OVER" if edge > 0 else "UNDER"

    k9        = features.get("k_per_9",       "N/A")
    recent    = features.get("recent_avg_ks",  "N/A")
    avg_ip    = features.get("recent_avg_ip",  "N/A")
    opp_k     = features.get("opp_k_pct",     "N/A")
    swstr     = features.get("swstr_pct",      None)
    stuff     = features.get("stuff_plus",     None)
    recent_n  = features.get("recent_n",       0)

    prompt = f"""You are a sharp MLB sports betting analyst evaluating a pitcher strikeout prediction.

PREDICTION SUMMARY
Pitcher:        {pitcher_name} ({team} vs {opponent})
Predicted Ks:   {predicted_ks}
Book O/U Line:  {book_line if book_line is not None else "N/A"}
Edge:           {f"{edge:+.1f} → lean {bet_direction}" if edge is not None else "No odds available"}

KEY STATS
K/9 (season):         {k9}
Avg Ks last {recent_n} starts: {recent}
Avg IP per start:     {avg_ip}
Opponent K%:          {f"{float(opp_k):.1%}" if opp_k != "N/A" else "N/A"}
SwStr% (whiff rate):  {f"{float(swstr):.1%}" if swstr else "N/A"}
Stuff+:               {stuff if stuff else "N/A"}

Score the CONFIDENCE in this prediction on a 1-10 scale:
1-3:  Low confidence — sparse data, pitcher is volatile, mixed signals
4-6:  Moderate — reasonable data but some uncertainty
7-9:  High — strong supporting stats, consistent pitcher, clear edge
10:   Very high — all signals align, deep sample, dominant matchup

Respond ONLY with valid JSON, no extra text:
{{"score": <integer 1-10>, "rationale": "<2-3 concise sentences explaining the score>"}}"""

    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=250,
            messages=[{"role": "user", "content": prompt}],
        )
        text = msg.content[0].text.strip()
        # Strip markdown code fences if present
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        data = json.loads(text.strip())
        score     = max(1, min(10, int(data["score"])))
        rationale = str(data["rationale"])
        return score, rationale
    except Exception as e:
        log.warning(f"Claude scoring failed for {pitcher_name}: {e}")
        return 5, "Scoring unavailable"


def score_hr_prediction(player_name: str, team: str, opponent: str,
                        predicted_hr: float, book_line, features: dict) -> tuple:
    """
    Formula-based HR confidence score (no Claude API call — batters number 150+
    per day so per-batter LLM calls are too slow and the pitcher prompt doesn't apply).
    """
    hr_per_game    = features.get("hr_per_game",    0.147)
    iso            = features.get("iso",             0.150)
    pitcher_factor = features.get("pitcher_factor",  1.0)
    park_factor    = features.get("park_factor",     1.0)
    recent_avg_hr  = features.get("recent_avg_hr")

    # Base: how much above league avg (0.147) is this batter?
    power_component = min(5.0, (hr_per_game / 0.147) * 2.5)
    # ISO quality signal (league avg 0.150)
    iso_component   = min(2.0, (iso / 0.150) * 1.0)
    # Favorable matchup (pitcher gives up HRs + HR-friendly park)
    matchup         = min(2.0, (pitcher_factor - 1.0) * 5.0 + (park_factor - 1.0) * 5.0 + 1.0)
    # Recent form boost
    form_boost = 0.5 if (recent_avg_hr and recent_avg_hr > hr_per_game * 1.2) else 0.0

    raw = power_component + iso_component + matchup + form_boost
    score = max(1, min(10, round(raw)))

    edge_str = ""
    if book_line is not None:
        edge = predicted_hr - book_line
        edge_str = f" Edge {edge:+.2f} vs {book_line} line."

    rationale = (
        f"{player_name} projects {predicted_hr:.2f} HRs — season rate {hr_per_game:.3f}/gm, "
        f"ISO {iso:.3f}, pitcher HR factor {pitcher_factor:.2f}, park {park_factor:.2f}.{edge_str}"
    )
    return score, rationale
