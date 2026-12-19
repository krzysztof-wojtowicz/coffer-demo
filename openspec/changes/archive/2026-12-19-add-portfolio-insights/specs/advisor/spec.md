# Spec Delta

## ADDED Requirements

### Requirement: Portfolio insights tool (F31)
Stocky SHALL be able to call a read-only tool that returns the portfolio analysis: currency effect, currency exposure, market exposure with the dominant market, and the fund look-through, with their dates and "szacunek" marks. It SHALL read only the current user's data and cached public market data, and make no network call. Amounts in its result SHALL be computed numbers, never estimated by the model (N04).

#### Scenario: Dominant market question
- **WHEN** the user asks "Na jakim rynku jestem najbardziej wystawiony?"
- **THEN** Stocky calls the portfolio insights tool, and the country and percent in its answer match the tool result, including that it is an estimate when marked so

#### Scenario: Currency effect question
- **WHEN** the user asks "Ile straciłem na kursie dolara?"
- **THEN** the amount in Stocky's answer equals the currency part of the USD positions from the tool result
