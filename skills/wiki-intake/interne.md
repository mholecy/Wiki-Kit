# Čo spustiť interne v deň, keď projekt príde

Zákazník na tieto otázky odpovedať nevie. Adresátov a cesty vo firme hovorí org vrstva (`policies/`).

## Legal a ochrana údajov
Zoznam tém na posúdenie, nie právna rada: čo z neho platí, určí Legal.

- Kto dá písomné stanovisko a kto ho zastúpi? Bez mena sa posúdenie nezačalo.
- Kto je zodpovedná osoba za ochranu údajov (DPO), ak ju firma má? Pri DPIA sa žiada jej rada (GDPR čl. 35 ods. 2).
- Poslať jednu stranu faktov: účel, druhy údajov, koho sa týkajú, krajiny, kto k nim má prístup, ktoré služby a AI ich spracúvajú a kde bežia, akú históriu chce zákazník.

Vypýtať si písomne:
- právny základ a či treba DPIA,
- osobitné kategórie údajov (čl. 9), napríklad zdravie,
- dobu uchovávania, informovanie ľudí a ako sa vybavia ich práva vrátane výmazu,
- záznam o spracúvaní (čl. 30),
- zmluvy so sprostredkovateľmi (čl. 28), aj s hostingom a AI, a prenosy mimo EÚ/EHP (kapitola V),
- automatizované rozhodovanie (čl. 22) a zaradenie podľa AI Act,
- či zmluvy s klientmi dovoľujú ich údaje takto použiť,
- pri HR nástroji: či treba informovať alebo zapojiť zástupcov zamestnancov; líši sa podľa krajiny,
- kto smie čítať audit,
- či smú byť reálne dáta v testovacom prostredí. Povolenie pre produkciu na to nestačí.

## IT
- Testovacie prostredie, prihlásenie, doména, databáza, úložisko, register obrazov, sieťové prestupy. Žiadať hneď, ako je známy názov aplikácie.
- Na veľkosť zdrojov ticket nečaká. Doplniť ju z vlastných manifestov, neprevziať z iného projektu.
- Prístup k zdrojovému systému: kto ho povolí a cez aký technický účet, nie osobný kľúč.
- Odosielanie e-mailov z aplikácie, ak nejaké posiela.
- Majú všetci používatelia, aj externisti, účet, ktorým sa prihlásia?
- Bezpečná cesta na prenos reálnych dát, ak nejaké budú.
- Schválenie nového AI nástroja alebo API, ak ho aplikácia volá.

## Sponzor
- Kto podpíše spustenie s reálnymi dátami?
- Kto platí vývoj, prevádzku a AI?
- Kto aplikáciu prevádzkuje a udržiava po spustení?
- Existuje alebo vzniká vo firme niečo podobné?

## Brány
| Brána | Musí platiť |
|---|---|
| Stavať na vymyslených dátach | je potvrdené, že údaje v podkladoch sú vymyslené; je jasné, či staviame, alebo len hostujeme; je určený človek, ktorý rozhoduje; máme zdroje prototypu; vieme, kto čo vidí |
| Testovacie prostredie | beží prostredie a prihlásenie; prototyp je skontrolovaný; vieme, kto testuje |
| Reálne dáta | je písomné stanovisko; je určené, kto bránu podpisuje; práva sú overené na serveri; doba uchovávania je nastavená; ľudia sú informovaní; záloha sa dá obnoviť; prípadná AI je schválená; kópie mimo aplikácie sú zmazané |
