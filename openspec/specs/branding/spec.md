# branding Specification

## Purpose
How the app presents itself to users: the product name Stockatoo, the cockatoo logo and favicon, and the theme accent colour with its contrast floors. Code identifiers (the `coffer` package, cookie and environment variables) are not covered. Supports N06.

## Requirements

### Requirement: Product name
The application SHALL present itself to users as "Stockatoo". The name SHALL appear as the wordmark next to the logo in the navbar and on the login and registration page, as the browser tab title, and in the registration consent text "Rozumiem, że moje dane finansowe będą przechowywane w aplikacji Stockatoo." No user-facing text SHALL show the former name "Coffer".

#### Scenario: Logged-in user sees the name
- **WHEN** a logged-in user opens any page
- **THEN** the navbar shows the logo followed by the wordmark "Stockatoo", and the browser tab title is "Stockatoo"

#### Scenario: Visitor sees the name before logging in
- **WHEN** a visitor opens the login or registration page
- **THEN** the page shows the logo and the wordmark "Stockatoo"

#### Scenario: Consent text names the app
- **WHEN** a visitor opens the registration form
- **THEN** the consent checkbox reads "Rozumiem, że moje dane finansowe będą przechowywane w aplikacji Stockatoo."

### Requirement: Logo and favicon
The logo SHALL be a cockatoo head in profile facing right: a white round head, three crest feathers that lean back and rise like a bar chart, coloured from theme red (shortest) through accent yellow to theme green (tallest), a small rounded graphite beak, and a dark eye. The logo SHALL keep these colours whatever the surrounding text colour, and SHALL stay recognisable at 16 px. The favicon SHALL show the logo on a dark rounded square that matches the app background.

#### Scenario: Logo in the navbar and on the login page
- **WHEN** the navbar or the login page is shown
- **THEN** the cockatoo logo is drawn in white, theme red, accent yellow, theme green and graphite, and contains no coffee cup or banknote

#### Scenario: Favicon in the browser tab
- **WHEN** the app is open in a browser tab
- **THEN** the tab icon is the cockatoo logo on a dark rounded square

### Requirement: Accent colour
The theme accent SHALL be the logo's crest yellow (`#F5B800`) and SHALL replace the former violet everywhere it was used: links, the active navigation item, focus rings, selected toggles and options, progress bars and the first chart series. Primary buttons SHALL use a darker yellow (`#D99A00`) with dark text. No violet accent SHALL remain in the theme apart from a chart series colour. The warning colour SHALL differ in hue from the accent, so a warning is never mistaken for an accent.

#### Scenario: Primary button
- **WHEN** a page shows a primary button
- **THEN** its fill is the dark yellow and its label is dark, not white

#### Scenario: Active navigation item and links
- **WHEN** the user is on a page linked from the navbar
- **THEN** that nav item is highlighted with the accent yellow on a soft yellow tint, and text links on the page are accent yellow

#### Scenario: Warning is distinguishable from accent
- **WHEN** a warning badge or message is shown next to accent-coloured elements
- **THEN** the warning uses an orange tone, not the accent yellow

### Requirement: Contrast floors for the theme
The theme SHALL keep the WCAG contrast floors on the dark grounds (background, surface, raised surface): at least 4.5:1 for accent text, for the label on a primary button, and for accent text on the soft accent tint, and at least 3:1 for the accent focus ring.

#### Scenario: Accent text on every ground
- **WHEN** accent-coloured text is drawn on the background, surface or raised surface
- **THEN** its contrast ratio is at least 4.5:1

#### Scenario: Primary button label
- **WHEN** a primary button label is drawn on the dark yellow fill
- **THEN** its contrast ratio is at least 4.5:1

#### Scenario: Focus ring
- **WHEN** a control gets keyboard focus
- **THEN** the accent focus ring has at least 3:1 contrast against the surrounding ground
