"""Score NBA player points predictions using Claude Haiku."""
import os, json, logging

log = logging.getLogger(__name__)


def score_prediction(player_name: str, team: str, opponent: str,
                     predicted_pts: float, book_line: float, features: dict) -> tuple:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return 5, "Anthropic API key not configured"

    edge = round(predicted_pts - book_line, 1) if book_line is not None else None
    direction = ("OVER" if edge > 0 else "UNDER") if edge is not None else None

    prompt = f"""You are a sharp NBA sports betting analyst evaluating a player points prediction.

PREDICTION SUMMARY
Player:         {player_name} ({team} vs {opponent})
Predicted Pts:  {predicted_pts}
Book O/U Line:  {book_line if book_line is not None else "N/A"}
Edge:           {f"{edge:+.1f} → lean {direction}" if edge is not None else "No odds available"}

KEY STATS
Season PPG:           {features.get("season_ppg", "N/A")}
Recent avg pts (last {features.get("recent_n", 5)} games): {features.get("recent_avg_pts", "N/A")}
Recent avg minutes:   {features.get("recent_avg_min", "N/A")}
Opp pts allowed/gm:  {features.get("opp_pts_all", "N/A")}
Home game:            {"Yes" if features.get("is_home") else "No"}
Opp factor:           {features.get("opp_factor", "N/A")}

Score CONFIDENCE in this prediction 1-10:
1-3: Low — volatile player, tough matchup, limited data
4-6: Moderate — reasonable data, some uncertainty
7-9: High — consistent scorer, clear edge, favorable matchup
10:  Very high — all signals align

Respond ONLY with valid JSON:
{{"score": <1-10>, "rationale": "<2-3 concise sentences>"}}"""

    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=250,
            messages=[{"role": "user", "content": prompt}],
        )
        text = msg.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        data = json.loads(text.strip())
        return max(1, min(10, int(data["score"]))), str(data["rationale"])
    except Exception as e:
        log.warning(f"Claude NBA scoring failed for {player_name}: {e}")
        return 5, "Scoring unavailable"
