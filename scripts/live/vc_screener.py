"""
Live check: VC Screener agent
Usage: python -m scripts.live.vc_screener   (from the project root; calls paid APIs)

Runs the screener with hardcoded sample data so you can calibrate
the prompt without touching Apify or web search.
Edit TEAM_DATA and MARKET_DATA below to test different scenarios.
"""

from dotenv import load_dotenv
load_dotenv()

from agents.vc_screener import score_deal

# ── Sample scenarios ───────────────────────────────────────────────────────────
# Switch SCENARIO to "strong", "medium", "weak", or "startup_alum" to test different inputs.

SCENARIO = "strong"

SCENARIOS = {
    "strong": {
        "team_data": """
FOUNDER: Alex Petrov
Location: United States
Followers: 12,400

Profile Summary:
Co-founder of DataFlow (acq. by Snowflake 2021). Previously VP Engineering at Segment (Series C, $175M raised).
Built and shipped real-time event pipeline from 0 to $8M ARR.

Top Experience:
- Co-Founder & CTO at DataFlow (2018–2021)
- VP Engineering at Segment (2015–2018)
- Senior Engineer at Palantir (2012–2015)

Education:
- BS Computer Science, MIT
""",
        "market_data": """
## MARKET
Market: DevTools / Data infrastructure. Data orchestration $6.4B (2024), projected $29.6B by 2033; broader data infrastructure >$100B (2025). Large market with significant growth potential driven by AI workloads.

## PRODUCT & COMPETITION
Product: Python-native orchestration runtime for AI/data pipelines, aimed at data teams outgrowing Airflow.
Competition: Crowded — Airflow (open source), Dagster ($33M Series B), Prefect (~$20M ARR); no clear Python-native winner for AI workloads, so differentiation is plausible.
""",
    },

    "medium": {
        "team_data": """
FOUNDER: Sophie Chen
Location: Germany
Followers: 3,200

Profile Summary:
10 years in enterprise software. Former product manager at SAP. Domain expert in supply chain.

Top Experience:
- Senior Product Manager at SAP (2016–2023)
- Product Analyst at McKinsey & Company (2013–2016)

Education:
- MBA, INSEAD
- BS Industrial Engineering, TU Munich
""",
        "market_data": """
## MARKET
Market: Supply chain software. Global supply chain management software $28B (2024), 11% CAGR. Large market with steady growth driven by post-COVID digitization.

## PRODUCT & COMPETITION
Product: Demand-planning SaaS for mid-market manufacturers.
Competition: SAP and Oracle dominate enterprise; Blue Yonder and o9 Solutions ($200M ARR) in mid-market; SMB fragmented — differentiation unclear.
""",
    },

    "weak": {
        "team_data": """
FOUNDER: James Miller
Location: United Kingdom
Followers: 890

Profile Summary:
Consultant with background in financial services. Recently launched first startup.

Top Experience:
- Senior Consultant at Deloitte (2018–2024)
- Analyst at Barclays (2015–2018)

Education:
- BA Economics, University of Leeds
""",
        "market_data": """
## MARKET
Market: FinTech. Global fintech $500B+ (2024); specific niche unclear. Proxy used: broad fintech.

## PRODUCT & COMPETITION
Product: Open-banking payments tool for UK SMBs.
Competition: Heavily crowded — Stripe, Plaid, Brex, Ramp, Mercury all well-funded; no visible differentiation.
""",
    },

    # First-time founder, no entrepreneurial history, but worked at well-known startups.
    # Per analyst feedback this should be GOOD tier → Decision 1.
    "startup_alum": {
        "team_data": """
FOUNDER: Marta Kowalska
Location: Poland
Followers: 2,100

Profile Summary:
Product person. Building in B2B payments.

Top Experience:
- Product Manager at Revolut (2020–2024)
- Software Engineer at Wiz (2018–2020)

Education:
- MSc Computer Science, Warsaw University of Technology
""",
        "market_data": """## MARKET
Market: FinTech. B2B payments $1.9T transaction volume (2024); B2B payments software ~$30B (2025). Large market with significant growth potential.

## PRODUCT & COMPETITION
Product: Automated cross-border supplier payments for EU mid-market companies.
Competition: Crowded — Airwallex, Wise Business, Payhawk; mid-market EU focus is a plausible wedge.
""",
    },
}

# ── Run ────────────────────────────────────────────────────────────────────────

data = SCENARIOS[SCENARIO]
print(f"\n{'='*60}")
print(f"SCENARIO: {SCENARIO.upper()}")
print(f"{'='*60}\n")
print("TEAM DATA:\n" + data["team_data"])
print("\nMARKET DATA:\n" + data["market_data"])
print(f"\n{'='*60}")
print("SCREENER OUTPUT")
print(f"{'='*60}\n")

DATA_AVAILABILITY = """- Team data source: LinkedIn profiles
- Founder profiles retrieved: 1
- Profiles with work history: 1 of 1
- Founders with missing or empty profiles: 0
- Company website: provided
- Market/product research: found
- Analyst additional context: none"""

result = score_deal(team_data=data["team_data"], market_data=data["market_data"], data_availability=DATA_AVAILABILITY)

print(f"Decision:  {result['decision']} ({'High' if result['decision'] == 1 else 'Medium' if result['decision'] == 2 else 'Low'} Priority)")
print(f"Data:       {result.get('data_sufficiency', 'N/A')} — {result.get('data_gaps', '')}")
print(f"Conviction: {result.get('conviction', 'N/A')}")
print(f"\nComment:\n{result['comment']}")
