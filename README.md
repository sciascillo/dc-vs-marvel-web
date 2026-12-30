<p align="center"><img src="assets/logo.png" alt="Ultimate Fight" width="420"></p>

# Ultimate Fight — PixiJS/WebGL2 (DC vs Marvel)

Ricostruzione completa nel browser del fan game **DC vs Marvel: IkemenB**,
decompilato dai file originali (SFF, AIR, CMD, CNS, SND, stage e
screenpack) e ricreato su **PixiJS/WebGL2**: grafica accelerata GPU,
60 fps, particelle ed effetti, caricamento progressivo per personaggio.

Gioca online:

https://sciascillo.github.io/dc-vs-marvel-web/

## Contenuto

- **42 personaggi giocabili** (21 DC / 21 Marvel), griglia di selezione
  3×14 con DC a sinistra e Marvel a destra, boss Doomsday, Darkseid e Thanos.
- **19 stage** originali con layer e parallasse.
- Modalità Arcade, Versus CPU, Versus 2P, Team, Training, Watch, Options.
- Mosse normali, speciali con comandi, super, prese, parata, combo,
  proiettili, CPU a più difficoltà, gamepad e touch.
- Musiche, voci ed effetti estratti dal gioco originale.

Controlli P1: frecce, A/S/D/E colpi, Q speciale, W super, Invio conferma,
Esc pausa/indietro. P2: F/G/R/V + 1–6.

## Pipeline

`tools/convert_chars.py` e `tools/convert_stages_audio.py` decompilano
personaggi, stage, screenpack e audio in atlanti WebP + manifest JSON
caricati solo quando servono.

## Crediti e disclaimer

Gioco originale **DC vs Marvel: IkemenB** di **Red Chariot**; grazie a
Menowapi per il testing. Autori di personaggi, stage e screenpack in
`CREDITS.txt`. Fan work non commerciale, non affiliato a DC, Marvel o
ai rispettivi proprietari. Personaggi e marchi appartengono ai legittimi
proprietari.
