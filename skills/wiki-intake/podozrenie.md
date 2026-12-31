# Keď kontrola hlási podozrenie

Súbor s podozrením sa neotvára, ani keď ho zákazník označil za vymyslený. Rozhoduje vlastník, nie agent.

## Čo spraví agent hneď
1. Prestane s podkladmi pracovať: neotvára ich, nekopíruje, neposiela, necommituje. Ak už v gite sú, len to povie; históriu sám neprepisuje.
2. Vlastníkovi ukáže výpis kontroly (cesty, druhy, počty, odtlačok) a požiada ho, aby súbory pozrel sám, mimo AI nástroja.
3. Založí otázku na vlastníka: sú údaje v podkladoch skutočné? Hodnoty do nej nepíše.
4. Pokračuje krokmi, ktoré podklady nepotrebujú.

## Čo rozhodne vlastník
| Rozhodnutie | Čo ďalej |
|---|---|
| Údaje sú vymyslené, poplach bol falošný | Do odpovede na otázku: kto, kedy, odtlačok. Agent smie podklady s týmto odtlačkom otvoriť. |
| Údaje sú skutočné | Podklady ostávajú zatvorené, postup nižšie. |
| Nevie | Pýta sa zákazníka a po jeho odpovedi rozhodne znova. Dovtedy ostávajú podklady zatvorené. |

Pri ďalšom behu s rovnakým odtlačkom platí zapísané rozhodnutie; aj zo zodpovedaných otázok ho nájde `wiki find --all <odtlačok>`. Iný odtlačok znamená iný obsah, rozhoduje sa znova. Preskočené priečinky a neprezreté časti (PDF, obrázky, súbory pod heslom) sa smú otvoriť, len keď ich rozhodnutie výslovne menuje.

## Keď sú údaje skutočné
Vlastník:
1. **Hneď to oznámi** osobe zodpovednej za ochranu údajov, Legal a bezpečnosti; kontakty sú v `policies/` org vrstvy. Či ide o porušenie ochrany údajov, posudzujú oni. Ak áno a treba ho hlásiť, GDPR čl. 33 dáva 72 hodín od zistenia, preto sa nečaká na úplný obraz. Keď kontakt chýba, hlási to bezpečnosti alebo IT a svojmu nadriadenému.
2. **Dá vedieť zákazníkovi,** že poslal skutočné údaje, a prestane ich od neho prijímať. Čo mu treba oznámiť formálne, určí Legal: ak údaje spracúvame pre neho, má sa o porušení dozvedieť bez zbytočného odkladu (GDPR čl. 33 ods. 2).
3. **Zistí kópie:** e-mail, chat, zdieľané priečinky, git, demo na webe, počítače, AI nástroje a účty, cez ktoré súbor prešiel.
4. **Nemaže naslepo:** čo zmazať a čo nechať ako dôkaz, povie ten, komu to oznámil. Uniknuté kľúče a heslá mení hneď ten, komu patria, často zákazník.
5. **Vypýta náhradu:** tie isté podklady s vymyslenými údajmi. Nová verzia ide znova cez kontrolu.

Agent do wiki zapíše len fakty: kedy sa na to prišlo, druh a počet údajov, kde kópie sú, komu a kedy sa to oznámilo, čo sa rozhodlo. Nikdy hodnoty ani mená dotknutých ľudí.
