# Tajomstvá (nikdy necommitovať)

Oba súbory musia patriť používateľovi agenta a mať práva `0600`, inak agent odmietne bežať.

## `accounts.json`: prihlásenie rodiča do EduPage, jeden záznam na školu
```json
{
  "skola-a": {"username": "rodic@example.com", "password": "..."},
  "skola-b": {"username": "rodic@example.com", "password": "..."}
}
```
Kľúč je subdoména školy (`skola-a` z `https://skola-a.edupage.org`). Poradie podľa abecedy určuje `school_1`, `school_2`…,
ktoré sa párujú s menami v `config/children.json`. Rodičovský účet môže mať aj viac detí: agent ich nájde sám
(`school_1_1`, `school_1_2`…, mená z EduPage; v `children.json` sa dajú zadať ako zoznam v poradí EduPage).

## `ha_token`
Long-lived access token z Home Assistanta (Profil → Bezpečnosť), jeden riadok.
Token musí patriť **administrátorovi** (zápis senzorov cez REST to vyžaduje). Odporúčanie: samostatný používateľ HA
pre agenta, aby sa dal token kedykoľvek zrušiť. Pozri [SECURITY.md](../SECURITY.md).

