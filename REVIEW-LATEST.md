# Latest review — 2026-12-01

### 1. Readout: The State of My Adventure Costa Rica
The data reveals a clear shift: **Reach** is our current primary currency, with a distinct preference for **Carousel** formats (13.02% engagement) over Reels (5.06%). While our Founder-led content and Cycling/Multi-sport categories drive the highest engagement, our reach is currently peaking on Saturdays and during the 14:00 hour. We are effectively building a community of "knowledge seekers," as evidenced by the high performance of posts detailing the physical realities of training (e.g., "The salt on your skin is the real measure"). We are currently in a "quality over quantity" phase where reach is modest, but engagement rates remain robust.

### 2. Proposed Changes
*   **REACH_FLOOR:** Maintain at **50**. With a small signal pool (67 eligible posts), increasing this would starve the learner of data; keeping it here ensures we continue to learn from our best-performing content.
*   **HALFLIFE_DAYS:** Reduce from **90 to 60**. Our recent performance data (Q3/Q4 2026) is significantly more indicative of current audience behavior than 2017–2025 data. A shorter half-life will force the learner to prioritize recent trends.
*   **SAVES_DEAD:** Maintain at **0.05**. Our current interaction mix shows `saved` at only 0.7%. This metric is currently too thin to serve as a reliable signal for content success; we should focus on `shares` (5.1%) and `eng_rate` instead.
*   **Captioner Brief (BRAND_PROMPT):** Update to explicitly favor the "Founder’s Perspective" and "Technical Knowledge" pillars. The data shows that when we share specific, grounded observations—like the "steel bridges" or "midday training blocks"—engagement spikes. The brief should encourage the writer to lead with a "sensory hook" followed by a "technical insight."

### 3. Experiments for the Next 30 Days

1.  **The "Saturday Carousel" Pivot:**
    *   **Action:** Shift all Saturday posts to the Carousel format, focusing exclusively on the "FOUNDER" or "ROUTE" pillars.
    *   **Metric:** Compare the `avg_reach` and `eng_rate` of these Saturday carousels against the current baseline of 544 reach/13% engagement.
2.  **The 14:00 Window Test:**
    *   **Action:** Move two high-value "KNOWLEDGE" pillar posts to the 14:00 CR time slot, as this slot currently shows our highest average reach (1,510).
    *   **Metric:** Observe if the reach multiplier holds or if it was an outlier of the small sample size (n=2).
3.  **The "Technical Hook" Experiment:**
    *   **Action:** For all posts, replace general captions with a specific, sensory-technical hook (e.g., "The salt on your skin," "The mountain sets the pace").
    *   **Metric:** Monitor `shares` and `eng_rate`. We are looking to move the `shares` needle above the current 5.1% average by providing content that feels like "insider knowledge."

***

*Note: These recommendations are based on the provided dataset. I await your approval before updating the `autopost.py` logic or the `BRAND_PROMPT`.*
