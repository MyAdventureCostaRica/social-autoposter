# Latest review — 2027-01-01

# System Review: My Adventure Costa Rica Auto-Poster

## 1. Readout

Across our eligible performance pool of 70 posts (52 within the last 12 months out of 327 posts with insights data), the primary live currencies driving our distribution are **likes** (85.9% of total interactions) and **shares** (5.0%), while saved interactions account for just 0.7%. In terms of content formats, multi-image visual storytelling leads efficiency: carousels average an engagement rate of 0.1178 ($n=8$) and single photos average 0.1086 ($n=13$), outperforming reels at 0.0501 ($n=41$). By content pillar, personal founder narratives earn the highest engagement rate at 0.1262 ($n=4$), followed by `EXPERIENCE` at 0.0617 ($n=5$) and `ROUTE` at 0.0564 ($n=27$). Distribution timing shows strong weekend reach performance: Saturdays lead with an average reach of 513 ($n=14$, 11 total shares) and Fridays follow at 271 average reach ($n=16$, 11 total shares), compared to lower mid-week reach baselines.

---

## 2. Proposed Changes

The following adjustments are proposed for owner review and approval prior to implementation:

1. **Learner Threshold Edit — Reduce `SAVES_DEAD` from `0.05` to `0.01` (Delta: `-0.04`)**
   * *Data rationale*: Saved posts represent only 0.7% (0.007) of our total interaction mix, whereas likes make up 85.9% and shares 5.0%. The current `SAVES_DEAD` baseline of 0.05 (5.0%) inappropriately marks high-performing posts as inactive simply because our audience engages via sharing and liking rather than saving. Adjusting `SAVES_DEAD` to 0.01 aligns the learner with actual audience behavior.
2. **Learner Threshold Edit — Maintain `REACH_FLOOR` at `50` and `HALFLIFE_DAYS` at `90` (Delta: `0`)**
   * *Data rationale*: With 52 of 70 eligible posts occurring in the last 12 months and top-performing posts recording reach values between 52 and 98 (e.g., 2026-10-03 single photo reach 98; 2026-09-13 carousel reach 52), the current floor of 50 effectively filters out low-signal noise without suppressing valid recent posts.
3. **Captioner Brief Edit — Prioritize Authentic Founder Scouting Narratives**
   * *Data rationale*: Content under the `FOUNDER` pillar generates our highest engagement rate (0.1262, $n=4$). Top-performing captions center on authentic personal reflections, such as *"Saturday I pinned on a race number for the first time since my heart attack..."* (0.1481 eng rate) and *"Sub-five hours, fourth overall — my fastest 50K..."* (0.1250 eng rate). We propose updating the `BRAND_PROMPT` to encourage first-person scouting insights and expedition reflections while strictly preserving our luxury-editorial voice, maintaining formal *usted* in Spanish references, and keeping the 80/20 value-to-invite ratio.

---

## 3. Experiments for the Next 30 Days

The following 3 experiments test specific optimizations grounded in statistically viable buckets ($n \ge 3$):

1. **Experiment 1: Shift 2 Weekly Posts from Reels to Multi-Slide Carousels**
   * *Hypothesis*: Increasing carousel output will raise overall feed engagement rate, as carousels currently average 0.1178 ($n=8$) compared to reels at 0.0501 ($n=41$). Top carousels like *"Mountain biking in Costa Rica means accepting that the trail eventually meets the water..."* (0.1346 eng rate) demonstrate that visual gallery narratives resonate strongly.
   * *Metric*: Average engagement rate across carousel posts over 30 days (Target: $>0.1000$).
2. **Experiment 2: Anchor Primary Route and Knowledge Content on Friday & Saturday**
   * *Hypothesis*: Scheduling core route and knowledge posts during high-reach weekend windows will maximize organic discovery and shares.
   * *Data grounding*: Saturday posts average a reach of 513 ($n=14$, 11 total shares) and Friday posts average 271 reach ($n=16$, 11 total shares), whereas Monday posts average 94 reach ($n=4$, 0 shares).
   * *Metric*: Average reach per post and total shares on weekend releases over 30 days (Target: $>300$ average reach per post).
3. **Experiment 3: Integrate Founder Voice into Cycling and Running Category Captions**
   * *Hypothesis*: Infusing `FOUNDER`-style personal scouting context into `CYCLING` (0.0835 avg eng rate, $n=13$) and `RUNNING` (0.0579 avg eng rate, $n=13$) posts will elevate interaction rates across sport content.
   * *Data grounding*: Captions framed around personal scouting experience (*"I have spent years scouting the ridges of Costa Rica, and I have learned one thing: the mountain sets the pace..."*) achieved an engagement rate of 0.1579.
   * *Metric*: Average engagement rate on `CYCLING` and `RUNNING` posts carrying a founder perspective (Target: $>0.1100$).
