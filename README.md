<p align="center"><img src="assets/logo.png" alt="Ultimate Fight" width="420"></p>

# Ultimate Fight — prototipo JS (DC vs Marvel)

Ricostruzione da zero in JavaScript leggero: sprite, animazioni, stage e
musiche estratti dal gioco originale e convertiti in atlanti web
(`tools/convert.py`, SFF v1/v2 + AIR → PNG/JSON). Niente più download da
778 MB né motore WASM che si blocca: la pagina parte subito.

Prototipo giocabile: titolo, menu Arcade/Versus CPU/Versus 2P/Training,
selezione personaggio, versus, match con CPU, lifebar/timer/round/power,
speciali, super, effetti e suoni. Eroi in questa ondata: Superman, Batman,
Wonder Woman, Flash, Captain America, Iron Man, Thor, Spider-Man.
Stage: Metropolis Rooftop, Gotham City, Asgard Bifrost, Oa Moon.
Prossime ondate: resto del roster fino a 42, poi espansione a 62.

La precedente versione Ikemen GO WASM resta nella storia della repo
(`scripts/prepare_content.py`).

Porting web giocabile nel browser di **DC vs Marvel: IkemenB**, picchiaduro
fan-made su motore Ikemen GO: 42 personaggi (21 DC / 21 Marvel), stage,
screenpack e musiche originali, senza installare nulla.

🎮 **Gioca online:** https://sciascillo.github.io/dc-vs-marvel-web/

## Come funziona

- Il motore è [Ikemen GO](https://github.com/ikemen-engine/Ikemen-GO)
  compilato in **WebAssembly** tramite il port
  [fiiight](https://github.com/mathmati/fiiight) di mathmati (commit pinnato
  nel workflow): grafica WebGL2, audio WebAudio, tastiera, gamepad e touch.
- Il contenuto del gioco **non è in questa repo**: a ogni build, GitHub
  Actions scarica l'archivio originale dalla sua pagina MediaFire, ne
  verifica dimensione e SHA-256, lo scompatta e lo pacchettizza in
  `content.zip` con caricamento progressivo (personaggi e stage vengono
  scaricati quando servono, non tutti all'avvio).
- La pagina è pubblicata con GitHub Pages tramite artifact Actions.

## Roster

**DC (21):** Superman, Batman, Wonder Woman, Flash, Green Lantern,
Green Arrow, Supergirl, Martian Manhunter, Shazam, Etrigan, Nightwing,
Starfire, Blue Beetle, Catwoman, Lex Luthor, Bane, Sinestro, Lobo, Despero,
Doomsday, Darkseid.

**Marvel (21):** Captain America, Iron Man, Thor, Hulk, Spider-Man,
She-Hulk, Hawkeye, Wolverine, Storm, Gambit, Psylocke, Ghost Rider,
Spider-Woman, Nova, Deadpool, Taskmaster, Magneto, Venom, Dr. Doom,
Dormammu, Thanos.

Obiettivo espansione: 62 personaggi (31/31) con, tra gli altri, Joker,
Harley Quinn, Aquaman, Cyborg, Raven, Deathstroke, Black Adam, Brainiac,
Zatanna, Poison Ivy, Black Panther, Doctor Strange, Scarlet Witch,
Black Widow, Daredevil, Loki, Cyclops, Jean Grey, Carnage e Punisher.

## Crediti

- Gioco originale **DC vs Marvel: IkemenB** di **Red Chariot**, spin-off di
  VSD e DC vs SNK; grazie a Menowapi per il testing.
- Autori dei singoli personaggi, stage e screenpack: elenco completo in
  `Credits.txt` dentro il gioco (tra gli altri Hannibal, Kal Elvis, Loganir,
  Alucard, Zvitor, Buyog, K99, Chimoru, Jmaxximus, O Ilusionista, Arkady,
  Acey, Gladiacloud, Infinite, Darkwolf).
- Motore **Ikemen GO** © Suehiro, K4thos e contributori — licenza MIT.
- Port WebAssembly **fiiight** © mathmati — licenza MIT.
- Porting web e packaging: sciascillo.

## Note legali

Fan game **non ufficiale e non commerciale**, senza affiliazione con DC,
Warner Bros., Marvel o Disney. Personaggi e marchi appartengono ai
rispettivi proprietari. Nessuna monetizzazione. Gli script di build in
questa repo sono distribuiti con licenza MIT; il contenuto del gioco resta
dei rispettivi autori.
