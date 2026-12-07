"""Template copy used in demo mode (no API key). Live mode lets Claude write this text instead."""


def demo_outreach(c: dict, s: dict, brand: dict, offer_type: str) -> tuple[str, str]:
    o = brand["offer"]
    name = c["handle"].strip("@").split(".")[0]
    fee = o["flat_fee_by_tier"].get(s["tier"], 0)
    comp = f"{o['seed_units']} shades of the lip oil to keep, plus {int(o['commission_rate'] * 100)}% commission on TikTok Shop sales from your video"
    if offer_type == "paid" and fee:
        comp += f", and a ${fee:,} flat fee"
    subject = f"Collab idea: {brand['product']} x {c['handle']}"
    body = f"""Hi {name},

I'm on the creator team at {brand['brand']}, the Korean lip care brand behind {brand['product']}.
I loved your video "{c['recent_video']}" and think your audience would enjoy trying our lip oil on camera.

What we'd love: 1 TikTok video (30-60 sec) with the TikTok Shop product link, posted within {o['post_window_days']} days of delivery.
What you get: {comp}.

Why it fits: {brand['approved_claims'][0].lower()}, and {brand['approved_claims'][1][0].lower() + brand['approved_claims'][1][1:]}.

Please turn on TikTok's commercial content setting and add #ad to the caption.

If you're open to it, just reply with your shipping address and favorite shade. Happy to answer any questions!

Best,
[Your name]
{brand['brand']} Creator Partnerships"""
    return subject, body


def demo_brief(brand: dict) -> str:
    o = brand["offer"]
    claims = "\n".join(f"{i}. {c}" for i, c in enumerate(brand["approved_claims"], 1))
    return f"""# {brand['product']} - Creator Content Brief

## Campaign overview
{brand['campaign_goal']}. Market: {brand['market']}. {brand['credentials']}.

## Product
- {brand['product']}, {brand['size']}, ${brand['price_usd']:.2f}
- Shades: {', '.join(brand['shades'])}

Key points (approved wording only):
{claims}

## Brand vibe
Keywords: {', '.join(brand['tone_keywords'])}. Natural light, close-up lips, real texture. Avoid heavy filters that change the shade.

## Hook ideas
- "This lip oil turns a different shade on everyone. Here's mine."
- "The viral K-beauty lip oil. Is it worth the hype?"
- "Clear oil vs. tinted oil: watch what happens on my lips."
- "My no-makeup-day lip in one swipe."

## Formats
| Format | What to show |
| --- | --- |
| GRWM | The lip oil as the final step of your look |
| Shade test | 2-3 shades on lips, then the tint after a few minutes |
| Wear test | Shine at first swipe, the tint a few hours later |

## Must-haves and don'ts
- Say "{brand['product']}" once, show it on your lips, add the TikTok Shop link.
- No medical claims ("heals", "treats", "cures"), no unapproved numbers, no negative brand comparisons.

## Deliverables and compensation
- 1 video, 30-60 sec, posted within {o['post_window_days']} days of delivery
- {o['seed_units']} shades to keep + {int(o['commission_rate'] * 100)}% commission on TikTok Shop sales from your video

## Disclosure
Turn on TikTok's commercial content setting and add #ad to the caption.
"""
