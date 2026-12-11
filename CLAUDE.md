# Regler för Claude i detta repo
- Projektet körs i Claude Code i molnet via schemalagda uppgifter, inte på en egen dator. Ingen process får förväntas leva mellan körningar.
- All konfiguration finns i config/config.toml. Hemligheter läses ALLTID från miljövariabler (FRED_API_KEY, SEC_CONTACT_EMAIL, NTFY_TOPIC, ev. EMAIL_*). Skriv aldrig nycklar, lösenord eller e-postadresser i filer som committas.
- Ändra inte strategireglerna i strategy/liquidity.py, s1_intraday.py, s2_swing.py, s3_fundamental.py utan att jag uttryckligen ber om det. Reglerna: svep med veke där kroppen inte stänger bortom nivån, SMT-divergens mot korrelerat par, entry på IFVG. Ingen framtidsläcka får införas.
- Efter varje kodändring: kör `python -m pytest -q`. Alla tester måste vara gröna innan du committar.
- Systemet ger beslutsunderlag, inte finansiell rådgivning, och lägger aldrig order.
- Tillstånd (databasen) sparas mellan körningar på grenen `data-state`, aldrig på main.
- Svara mig på svenska.
