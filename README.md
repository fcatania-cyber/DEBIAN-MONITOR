<p align="center">
  <img src="docs/banner.svg" alt="DEBIAN MONITOR — Hardware, servizi e controllo. Tutto nella tray." width="100%">
</p>

<p align="center">
  <strong>Un piccolo centro di controllo per il tuo desktop Linux.</strong><br>
  Temperature, carico di RAM, CPU e GPU, memoria video e servizi di sistema:<br>
  a portata di clic, senza tenere aperto un terminale.
</p>

<p align="center">
  <a href="#cosa-fa">Funzionalità</a> ·
  <a href="#installazione">Installazione</a> ·
  <a href="#come-si-usa">Utilizzo</a> ·
  <a href="#personalizzazione">Personalizzazione</a> ·
  <a href="#avvio-automatico">Avvio automatico</a>
</p>

---

## Cosa fa

DEBIAN-MONITOR vive nella tray di KDE Plasma. Un clic apre il pannello dei comandi; il monitor hardware compare quando lo vuoi tu, oppure quando una temperatura raggiunge la soglia critica configurata.

| Hardware | Servizi | Desktop |
| --- | --- | --- |
| RAM fisica utilizzata in percentuale | — | Primo quadrante a sinistra |
| Utilizzo e temperatura CPU | Stato dei servizi systemd | Icona nella tray sensibile allo stato termico |
| Utilizzo e temperatura GPU NVIDIA | Start e Stop con autorizzazione grafica | Pannello persistente, richiudibile con un clic |
| VRAM utilizzata e totale in GiB | Ultime 100 righe del journal | Finestre compatte con angoli arrotondati |
| Cinque indicatori circolari | Controlli locali e tramite SSH | Layout GTK4 e stile CSS modificabili |

Le letture mancanti vengono indicate come non disponibili: non sono mostrate come temperature a zero.

## Requisiti

| Componente | Requisito |
| --- | --- |
| Sistema di riferimento | Linux con systemd, KDE Plasma e sessione X11 |
| Python | Testato con **3.13.5**; altre versioni non ancora verificate |
| Interfaccia | GTK 4.10 o successivo, PyGObject e Cairo |
| CPU | `lm-sensors` e `psutil` |
| GPU | Driver NVIDIA con `nvidia-smi`, se si desiderano le metriche GPU |
| Autorizzazione locale | `pkexec` e agente Polkit del desktop |
| Monitoraggio remoto | Client SSH e accesso tramite chiave già configurato |

L’applicazione è stata provata sul desktop Debian/KDE dell’autore. Altri desktop e distribuzioni richiedono verifica. Posizionamento e mantenimento in primo piano delle finestre sono pensati per **X11**; il supporto completo a Wayland non è dichiarato.

Non servono Qt, GTK3 o AppIndicator. Non vengono avviati server HTTP né aperte porte aggiuntive.

## Installazione

I comandi seguenti si riferiscono a Debian e distribuzioni derivate con i pacchetti indicati disponibili. Porta i file del repository in `~/DEBIAN-MONITOR`, oppure scegli una directory a piacere.

### 1. Installa le dipendenze

```bash
sudo apt install python3-venv python3-gi python3-gi-cairo \
  gir1.2-gtk-4.0 python3-psutil python3-xlib lm-sensors pkexec
```

Per le metriche NVIDIA è necessario che `nvidia-smi` funzioni già sul sistema.

### 2. Crea l’ambiente Python

Dalla directory del repository, verifica prima la versione dell’interprete:

```bash
python3 --version
python3 -m venv --system-site-packages .venv
```

La versione usata e verificata dall’autore è **Python 3.13.5**. Il comando `python3` dipende dalla distribuzione: se indica una versione diversa, la compatibilità va verificata. Non è stato eseguito un collaudo con Python 3.11 o 3.12.

L’opzione `--system-site-packages` rende disponibili nel virtualenv le librerie GTK e Cairo installate con il gestore pacchetti. Gli altri pacchetti Python sono elencati in `requirements.txt`; con le dipendenze di sistema sopra indicate sono già disponibili.

Verifica il runtime:

```bash
.venv/bin/python3 -c "import gi, cairo, psutil, Xlib; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk; print('GTK', Gtk.get_major_version(), Gtk.get_minor_version())"
```

La versione stampata deve essere almeno 4.10.

### 3. Prepara la configurazione

```bash
cp .env.example .env
cp config.example.toml config.toml
```

L’esempio usa il profilo generico `LOCAL`. In `config.toml` abilita i sensori e i servizi presenti sul tuo computer. La GPU e i servizi di esempio sono inizialmente disabilitati.

Per una GPU NVIDIA:

```toml
[machines.LOCAL.sensors.local]
cpu = true
gpu = true
cpu_warning = 80
cpu_critical = 90
gpu_warning = 75
gpu_critical = 85
```

Modifica la sezione già presente, senza duplicarla. Le soglie sono valori iniziali configurabili, da adattare al proprio hardware.

Per aggiungere un servizio, decommenta il relativo esempio o aggiungi una voce:

```toml
[[machines.LOCAL.services]]
name = "Nginx"
unit = "nginx.service"
target = "local"
```

Ogni servizio aggiunge una scheda con stato, Start/Stop e Log.

### 4. Avvia

```bash
.venv/bin/python3 main.py
```

Configurazione, layout e CSS vengono cercati accanto a `main.py`: puoi avviare lo script anche da un’altra directory o tramite un collegamento simbolico.

Sono disponibili le opzioni `--env`, `--config`, `--ui`, `--monitor-ui` e `--css` per scegliere file diversi.

## Come si usa

| Azione | Risultato |
| --- | --- |
| Clic sulla tray, con entrambe le finestre nascoste | Apre il pannello |
| Clic su **Apri monitor** | Nasconde il pannello e apre i sei quadranti |
| Clic sulla tray, con il monitor aperto | Chiude il monitor; il pannello resta nascosto |
| Nuovo clic sulla tray | Riapre il pannello |
| Clic sulla tray, con il solo pannello aperto | Chiude il pannello |
| **Start / Stop** | Richiede l’autorizzazione del desktop, se necessaria, ed esegue il comando |
| **Log** | Apre il journal del servizio |
| **Refresh** | Aggiorna sensori e stato dei servizi |
| **Exit** | Chiude l’applicazione |

Anche il clic destro sulla tray usa la stessa logica. **Esc** nel pannello nasconde le due finestre; nel monitor nasconde i quadranti.

Il monitor dei quadranti è avviabile anche da solo:

```bash
.venv/bin/python3 monitor.py
```

Chiudi l’eventuale istanza standalone prima di usare quella integrata nella tray.

Il primo quadrante a sinistra mostra la **RAM fisica utilizzata in percentuale**, calcolata come `(totale − disponibile) / totale × 100` tramite `psutil.virtual_memory().percent`. La memoria recuperabile è considerata disponibile; la swap non è inclusa.

### Colori e allarmi

| Colore della tray | Stato |
| --- | --- |
| Verde | Temperature sotto le soglie di avviso |
| Ambra | Almeno una temperatura sopra la soglia di avviso |
| Rosso | Almeno una temperatura alla soglia critica o superiore |
| Grigio | Letture assenti o incomplete |

Il colore dell’icona è attivo; la lunghezza dell’arco e il tracciato al centro sono grafica decorativa e non rappresentano una percentuale.

Il controllo termico continua anche con le finestre nascoste. Un nuovo evento critico nasconde il pannello e apre il monitor. Se lo richiudi, non viene riaperto a ogni lettura: lo stesso sensore si riabilita soltanto dopo essere sceso di almeno **3 °C** sotto la propria soglia critica.

I quadranti mostrano l’hardware **locale** e la prima GPU NVIDIA. Il controllo termico può includere anche host remoti: il tooltip della scheda di stato identifica host e sensore interessati.

### Autorizzazione dei servizi

Le operazioni locali Start/Stop usano `pkexec`: la password viene richiesta dalla finestra di autorizzazione del desktop e non passa attraverso Python.

L’annullamento lascia il comando ineseguito. L’attesa massima del comando è di 120 secondi. Non vengono modificate automaticamente regole Polkit o configurazioni sudo.

La visibilità del journal dipende dai permessi dell’utente.

## Host remoti via SSH

Configura e verifica prima l’accesso tramite chiave, usando un alias di `~/.ssh/config`:

```bash
ssh -o BatchMode=yes my-server true
```

In `config.example.toml` sono presenti sezioni commentate per aggiungere un target remoto, i suoi sensori e i suoi servizi.

Per gli host remoti Start/Stop mantiene `sudo -n systemctl`: i permessi vanno predisposti sull’host remoto. La finestra Polkit locale non autentica comandi sul server SSH.

## Personalizzazione

### Layout con Cambalache

`main.ui` e `monitor.ui` sono file GTK4 Builder, importabili in [Cambalache](https://gitlab.gnome.org/jpu/cambalache).

| File / oggetto | Cosa puoi modificare |
| --- | --- |
| `main.ui` → `control_window` | Layout del pannello, etichette, spaziature e pulsanti |
| `main.ui` → `service_row` | Scheda riutilizzata per ogni servizio configurato |
| `main.ui` → `log_window` | Finestra del journal |
| `monitor.ui` | Dimensioni, disposizione e spaziature delle sei aree grafiche |
| `main.css` | Colori, bordi, font e stile delle schede |

**I quadranti non sono widget circolari già pronti.** Sono disegnati da Python con Cairo dentro sei `GtkDrawingArea`. In Cambalache vedrai quindi le aree rettangolari, non gli archi e i valori: è il comportamento previsto.

Per modificare il disegno dei quadranti intervieni su `CircularGauge` in `monitor.py`. Mantieni gli ID degli oggetti esistenti: il codice li usa per collegare controlli e dati. L’aggiunta di una nuova azione richiede anche il relativo callback Python.

Esporta i layout negli stessi file `.ui` e riavvia l’applicazione per applicare le modifiche.

### Struttura del codice

| File | Responsabilità |
| --- | --- |
| `main.py` | Applicazione GTK4, pannello, controlli servizi e coordinamento |
| `monitor.py` | Cinque quadranti hardware e modalità standalone |
| `backend.py` | Sensori, comandi systemd, autorizzazione e SSH |
| `config.py` | Lettura dei profili e della configurazione |
| `thermal.py` | Soglie e riarmo degli allarmi |
| `tray.py` | StatusNotifierItem via D-Bus e icona |
| `desktop.py` | Posizionamento X11 e gestione di Esc |

Le letture dei sensori e i comandi esterni vengono eseguiti su thread di lavoro, lasciando libero il ciclo grafico.

## Avvio automatico

È incluso un **servizio systemd utente**, da usare senza `sudo`. Il file di esempio assume questa disposizione:

- progetto in `~/DEBIAN-MONITOR`;
- interprete in `~/DEBIAN-MONITOR/.venv/bin/python3`.

Se usi percorsi diversi, modifica `WorkingDirectory` ed `ExecStart` in `systemd/debian-monitor.service`.

Chiudi prima l’eventuale istanza avviata manualmente. Poi, dalla directory del repository:

```bash
mkdir -p ~/.config/systemd/user
cp systemd/debian-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now debian-monitor.service
```

Il servizio è collegato a `graphical-session.target`: il comportamento all’accesso va verificato nel proprio desktop.

Comandi utili:

```bash
systemctl --user status debian-monitor.service
systemctl --user restart debian-monitor.service
systemctl --user stop debian-monitor.service
journalctl --user -u debian-monitor.service -n 40 --no-pager
```

## Verifiche e problemi comuni

I test logici si eseguono dalla directory del repository, senza desktop o accesso ai servizi reali:

```bash
.venv/bin/python3 -m unittest discover -s . -p 'test_*.py'
```

Coprono configurazione, backend, autorizzazione, allarmi e sequenza delle finestre. Nei test le operazioni esterne sono simulate; GTK, tray e hardware reali vanno verificati sul desktop.

| Problema | Controllo |
| --- | --- |
| `No module named gi` o Cairo mancante | Installa i pacchetti di sistema e crea la venv con `--system-site-packages` |
| File di configurazione non trovato | Copia entrambi gli esempi in `.env` e `config.toml` |
| CPU non disponibile | Esegui `sensors -j` e verifica che il sistema esponga sensori |
| GPU non disponibile | Esegui `nvidia-smi`; per schede non NVIDIA le metriche GPU non sono implementate |
| Nessuna finestra password per Start/Stop | Verifica `pkexec` e che l’agente Polkit di Plasma sia in esecuzione |
| Posizione delle finestre diversa da quella attesa | Verifica di usare una sessione X11 |
| Tray non disponibile | Controlla la tray di Plasma; l’applicazione mostra il pannello come alternativa |

## Autore e collaborazione

Un progetto di **Francesco**, nato per avere sotto controllo la propria workstation Linux e condividere uno strumento utile.

> realizzato in collaborazione con Nova il mio collega su ChatGpt

## Licenza

Distribuito con licenza [MIT](LICENSE).

Copyright (c) 2026 Francesco.

Puoi usare, modificare e ridistribuire il progetto, anche in prodotti commerciali, conservando l’avviso di copyright e il testo della licenza nelle copie o nelle parti sostanziali del software. Il testo completo è nel file `LICENSE`.
