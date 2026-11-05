# Customer Review Analyzer

A tool that analyses a business's customer reviews, identifies strengths and recurring problems, and suggests practical improvements. Each conclusion links to the reviews that support it, and uncertain cases are flagged for human review.

## Theory

We believe business managers will make better strategic decisions by identifying recurring customer problems and prioritising actionable improvements, because LLMs are strong at analysing large volumes of unstructured text and identifying patterns.

This breaks if the AI generates inaccurate conclusions, misinterprets reviews, or provides unsupported recommendations, so we link every finding to its supporting reviews, use code to verify numerical results, and flag uncertain cases for human review.

We would know it works if the system correctly identifies at least 80% of the main issues found by human reviewers and provides verifiable evidence for every recommendation.
