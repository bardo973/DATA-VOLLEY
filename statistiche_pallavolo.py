"""Volley Statistiche — app locale per partite, senza allenamenti.
Avvio: python -m streamlit run statistiche_pallavolo.py
"""
from pathlib import Path
from datetime import datetime, date
import base64
import copy
import hashlib
import csv
import io
import json
import os
import uuid
from collections import Counter

APP_DIR = Path(__file__).resolve().parent
DATA_FILE = APP_DIR / 'volley_statistiche_dati.json'
BACKUP_FILE = APP_DIR / 'volley_statistiche_dati.precedente.json'
ROLES = ['Palleggiatrice', 'Centrale', 'Libero', 'Opposto', 'Banda']
OUTCOMES = {
    'Battuta': ['Ace', 'In gioco', 'Errore'],
    'Ricezione': ['Perfetta (3)', 'Positiva (2)', 'Negativa (1)', 'Errore (0)'],
    'Attacco': ['Punto', 'In gioco', 'Errore', 'Murato'],
    'Muro': ['Punto', 'Tocco utile', 'Errore'],
    'Difesa': ['Positiva', 'Negativa'],
    'Altro': ['Punto squadra', 'Errore squadra'],
}


def uid():
    return uuid.uuid4().hex


def empty_data():
    return {'version': 1, 'team': 'La mia squadra', 'players': [], 'matches': [], 'actions': []}


def validate_data(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Il file non è un backup compatibile di Volley Statistiche.')
    if not isinstance(data.get('team'), str) or not data['team'].strip():
        raise ValueError('Il nome della squadra non è valido.')
    for key in ('players', 'matches', 'actions'):
        if not isinstance(data.get(key), list):
            raise ValueError('Il backup non contiene tutte le sezioni richieste.')
        ids = [item.get('id') for item in data[key] if isinstance(item, dict)]
        if len(ids) != len(data[key]) or any(not isinstance(x, str) or not x for x in ids) or len(ids) != len(set(ids)):
            raise ValueError('Il backup contiene identificativi mancanti o duplicati.')
    pids = {p['id'] for p in data['players']}
    mids = {m['id'] for m in data['matches']}
    for p in data['players']:
        if not isinstance(p.get('name'), str) or not p['name'].strip() or p.get('role') not in ROLES:
            raise ValueError('Una giocatrice nel backup non è valida.')
        if type(p.get('number')) is not int or not 0 <= p['number'] <= 99 or type(p.get('active')) is not bool:
            raise ValueError('Numero di maglia o stato della giocatrice non valido.')
    for m in data['matches']:
        if not isinstance(m.get('opponent'), str) or not m['opponent'].strip():
            raise ValueError('Avversaria mancante nel backup.')
        try:
            date.fromisoformat(m.get('date', ''))
        except (ValueError, TypeError):
            raise ValueError('Una data nel backup non è valida.') from None
        if not isinstance(m.get('competition'), str) or not isinstance(m.get('notes'), str):
            raise ValueError('Dettagli della partita non validi.')
        if not isinstance(m.get('sets'), list) or len(m['sets']) != 5:
            raise ValueError('I punteggi dei set non sono validi.')
        for s in m['sets']:
            if not isinstance(s, dict) or type(s.get('played')) is not bool or any(type(s.get(k)) is not int or not 0 <= s[k] <= 100 for k in ('us', 'them')):
                raise ValueError('Un punteggio nel backup non è valido.')
    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('Impostazioni non valide.')
    for option in ('background_transparency', 'panel_opacity'):
        if option in settings and (type(settings[option]) is not int or not 0 <= settings[option] <= 100):
            raise ValueError('La trasparenza dello sfondo non è valida.')
    image = settings.get('background', '')
    if not isinstance(image, str) or len(image) > 15000000:
        raise ValueError('Immagine di sfondo non valida.')
    if image:
        try:
            raw_image = base64.b64decode(image, validate=True)
            from PIL import Image
            with Image.open(io.BytesIO(raw_image)) as im:
                if im.format != 'JPEG' or im.width > 2000 or im.height > 2000:
                    raise ValueError()
                im.verify()
        except Exception:
            raise ValueError('Immagine di sfondo non valida.') from None
    for match in data['matches']:
        service = match.get('service', {})
        if not isinstance(service, dict) or any(k not in {'1', '2', '3', '4', '5'} or type(v) is not bool for k, v in service.items()):
            raise ValueError('Lo stato del servizio nel backup non è valido.')
        courts = match.get('courts', {})
        if not isinstance(courts, dict):
            raise ValueError('Le formazioni nel backup non sono valide.')
        for set_key, court in courts.items():
            if set_key not in {'1', '2', '3', '4', '5'} or not isinstance(court, dict) or set(court) != {str(i) for i in range(1, 7)}:
                raise ValueError('Una formazione nel backup non è valida.')
            used = [pid for pid in court.values() if pid is not None]
            if any(pid not in pids for pid in used) or len(used) != len(set(used)):
                raise ValueError('La formazione contiene giocatrici duplicate o mancanti.')
        links_by_set = match.get('libero_replacements', {})
        if not isinstance(links_by_set, dict):
            raise ValueError('Sostituzioni libero non valide.')
        for set_key, links in links_by_set.items():
            if set_key not in {'1', '2', '3', '4', '5'} or not isinstance(links, dict):
                raise ValueError('Sostituzioni libero non valide.')
            for lib, original in links.items():
                ps = {p['id']: p for p in data['players']}
                court = match.get('courts', {}).get(set_key, {})
                if lib not in ps or original not in ps or ps[lib]['role'] != 'Libero' or ps[original]['role'] == 'Libero' or lib not in court.values() or original in court.values():
                    raise ValueError('Collegamento tra libero e titolare non valido.')
    for a in data['actions']:
        if a.get('match_id') not in mids or (a.get('player_id') is not None and a['player_id'] not in pids):
            raise ValueError('Un’azione fa riferimento a una partita o giocatrice mancante.')
        if a.get('skill') not in OUTCOMES or a.get('outcome') not in OUTCOMES[a['skill']] or type(a.get('set')) is not int or not 1 <= a['set'] <= 5:
            raise ValueError('Un’azione contiene valori non validi.')
        if (a['skill'] == 'Altro') != (a.get('player_id') is None):
            raise ValueError('L’attribuzione di un’azione non è valida.')
        if not isinstance(a.get('created'), str):
            raise ValueError('Data di registrazione mancante.')
    return data


def load_data():
    if not DATA_FILE.exists():
        return empty_data()
    return validate_data(json.loads(DATA_FILE.read_text(encoding='utf-8')))


def save_data(data):
    validate_data(data)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    tmp = DATA_FILE.with_suffix('.tmp')
    if DATA_FILE.exists():
        BACKUP_FILE.write_bytes(DATA_FILE.read_bytes())
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, DATA_FILE)


def percent(n, d):
    return round(100 * n / d, 1) if d else None


def statistics(actions):
    c = Counter((a['skill'], a['outcome']) for a in actions)
    total = lambda skill: sum(v for (s, _), v in c.items() if s == skill)
    serve, receive, attack, block, defense = (total(s) for s in ['Battuta', 'Ricezione', 'Attacco', 'Muro', 'Difesa'])
    ace = c['Battuta', 'Ace']
    kills = c['Attacco', 'Punto']
    attack_errors = c['Attacco', 'Errore']
    blocked = c['Attacco', 'Murato']
    blocks = c['Muro', 'Punto']
    errors = c['Battuta', 'Errore'] + c['Ricezione', 'Errore (0)'] + attack_errors + blocked + c['Muro', 'Errore'] + c['Altro', 'Errore squadra']
    return {
        'Azioni': len(actions), 'Punti rilevati': ace + kills + blocks + c['Altro', 'Punto squadra'],
        'Errori / attacchi murati': errors, 'Battute': serve, 'Ace': ace,
        'Errori battuta': c['Battuta', 'Errore'], 'Ace %': percent(ace, serve),
        'Ricezioni': receive, 'Ricezioni perfette': c['Ricezione', 'Perfetta (3)'],
        'Ricezioni positive': c['Ricezione', 'Positiva (2)'], 'Errori ricezione': c['Ricezione', 'Errore (0)'],
        'Ricezione positiva %': percent(c['Ricezione', 'Perfetta (3)'] + c['Ricezione', 'Positiva (2)'], receive),
        'Ricezione perfetta %': percent(c['Ricezione', 'Perfetta (3)'], receive),
        'Efficienza ricezione %': percent(c['Ricezione', 'Perfetta (3)'] - c['Ricezione', 'Errore (0)'], receive),
        'Efficienza battuta %': percent(ace - c['Battuta', 'Errore'], serve),
        'Attacchi': attack, 'Punti attacco': kills, 'Errori attacco': attack_errors, 'Attacchi murati': blocked,
        'Attacco vincente %': percent(kills, attack), 'Efficienza attacco %': percent(kills - attack_errors - blocked, attack),
        'Azioni muro': block, 'Muri punto': blocks, 'Tocchi utili muro': c['Muro', 'Tocco utile'],
        'Errori muro': c['Muro', 'Errore'], 'Efficienza muro %': percent(blocks - c['Muro', 'Errore'], block), 'Difese': defense, 'Difese positive': c['Difesa', 'Positiva'],
        'Difesa positiva %': percent(c['Difesa', 'Positiva'], defense),
    }


def csv_bytes(rows):
    if not rows:
        return b''
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter=';')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def match_result(match):
    finished = [s for s in match['sets'] if s['played']]
    ours = sum(s['us'] > s['them'] for s in finished)
    theirs = sum(s['them'] > s['us'] for s in finished)
    return f'{ours}–{theirs}' if finished else 'Non inserito'


# Posizioni viste dalla nostra metà campo: rete in alto.
# Il percorso seguente è antiorario: 4 → 5 → 6 → 1 → 2 → 3 → 4.
CCW = ['4', '5', '6', '1', '2', '3']


def court_for(match, set_no):
    return match.setdefault('courts', {}).setdefault(str(set_no), {str(i): None for i in range(1, 7)})


def rotate_court(court, direction=1, replacements=None):
    old = dict(court)
    for i, position in enumerate(CCW):
        court[CCW[(i + direction) % 6]] = old[position]
    if replacements is not None:
        for position in ('2', '3', '4'):
            pid = court[position]
            if pid in replacements:
                court[position] = replacements.pop(pid)


def is_winner(skill, outcome):
    return (skill, outcome) in {('Battuta', 'Ace'), ('Attacco', 'Punto'), ('Muro', 'Punto'), ('Altro', 'Punto squadra')}



def libero_links(match, set_no):
    return match.setdefault('libero_replacements', {}).setdefault(str(set_no), {})


def place_player(match, set_no, pid, position, players):
    court = court_for(match, set_no)
    links = libero_links(match, set_no)
    is_libero = players[pid]['role'] == 'Libero'
    current_position = next((z for z, value in court.items() if value == pid), None)
    if current_position == position:
        return
    old = court[position]
    if is_libero:
        if position not in ('1', '5', '6'):
            raise ValueError('Il libero può entrare solo in seconda linea: zone 1, 5 e 6.')
        if current_position:
            raise ValueError('Per spostare il libero, fallo prima uscire: deve restare associato alla giocatrice sostituita.')
        if any(players[value]['role'] == 'Libero' for value in court.values() if value):
            raise ValueError('Può esserci un solo libero in campo alla volta.')
        if old is None:
            raise ValueError('Inserisci prima la giocatrice titolare da sostituire in questa zona, poi il libero.')
        links[pid] = old
    else:
        if pid in links.values() and (old not in links or links.get(old) != pid):
            raise ValueError('Questa giocatrice è sostituita dal libero: può rientrare solo al suo posto.')
        if old in links:
            original = links[old]
            if pid != original:
                raise ValueError('Al posto del libero deve rientrare la giocatrice che aveva sostituito.')
            links.pop(old)
        if current_position:
            if old and players[old]['role'] == 'Libero':
                raise ValueError('Fai uscire il libero prima di scambiare le posizioni.')
            court[current_position] = old
    court[position] = pid


def remove_player(match, set_no, position):
    court = court_for(match, set_no)
    links = libero_links(match, set_no)
    old = court[position]
    court[position] = links.pop(old) if old in links else None


def service_for(match, set_no):
    return match.setdefault('service', {}).setdefault(str(set_no), False)


def point_side(skill, outcome):
    if is_winner(skill, outcome):
        return 'us'
    if (skill, outcome) in {('Battuta', 'Errore'), ('Ricezione', 'Errore (0)'),
                           ('Attacco', 'Errore'), ('Attacco', 'Murato'),
                           ('Muro', 'Errore'), ('Altro', 'Errore squadra')}:
        return 'them'
    return None


def apply_live_event(match, action, before=None):
    set_no = action['set']
    serving = service_for(match, set_no) if before is None else before
    # Un ace / errore di battuta presuppone che stessimo servendo.
    if action['skill'] == 'Battuta':
        serving = True
    side = point_side(action['skill'], action['outcome'])
    rotated = side == 'us' and not serving
    action.update(live_win=side == 'us', point_side=side, rotated=rotated,
                  service_before=serving, live_version=2)
    if side:
        action['court_before'] = dict(court_for(match, set_no))
        action['links_before'] = dict(libero_links(match, set_no))
        score = match['sets'][set_no - 1]
        score[side] += 1
        score['played'] = False
        if rotated:
            rotate_court(court_for(match, set_no), 1, libero_links(match, set_no))
        match.setdefault('service', {})[str(set_no)] = side == 'us'
        action['court_after'] = dict(court_for(match, set_no))
        action['links_after'] = dict(libero_links(match, set_no))


def revert_live_event(match, action, restore_service=True):
    # Le azioni della prima versione non avevano metadati di servizio.
    side = action.get('point_side', 'us' if action.get('live_win') else None)
    if side:
        score = match['sets'][action['set'] - 1]
        score[side] = max(0, score[side] - 1)
        score['played'] = False
        if action.get('rotated', action.get('live_win', False)):
            if action.get('court_after') == court_for(match, action['set']) and action.get('links_after') == libero_links(match, action['set']):
                current_court = court_for(match, action['set'])
                current_court.clear()
                current_court.update(action['court_before'])
                current_links = libero_links(match, action['set'])
                current_links.clear()
                current_links.update(action['links_before'])
            else:
                rotate_court(court_for(match, action['set']), -1, libero_links(match, action['set']))
        if restore_service and 'service_before' in action:
            match.setdefault('service', {})[str(action['set'])] = action['service_before']


def main():
    import streamlit as st
    import pandas as pd

    st.set_page_config(page_title='Volley Statistiche', page_icon='🏐', layout='wide')
    # Palette della foto di riferimento, con testo ad alto contrasto.
    st.markdown("""<style>
    .stApp {background:#179a8a;color:#073e39;}
    [data-testid="stMainBlockContainer"] {background:rgba(64,178,168,.80);border-radius:12px;padding-top:2rem;padding-bottom:2rem;}
    [data-testid="stSidebar"],[data-testid="stSidebarContent"] {background:#40b2a8;color:#073e39;border-right:2px solid #087f74;}
    [role="dialog"] {background:#d8f1ec;color:#073e39;}
    .stApp label,.stApp [data-testid="stWidgetLabel"],
    .stApp [data-testid="stCaptionContainer"],.stApp [data-testid="stMetricLabel"],
    .stApp [data-testid="stMetricValue"],.stApp [data-testid="stMarkdownContainer"] {color:#073e39!important;}
    .stApp button [data-testid="stMarkdownContainer"] {color:inherit!important;}
    .stApp button {color:#073e39;background:#b9e4de;border-color:#087f74;}
    .stApp button:hover {background:#ffba47;color:#073e39;border-color:#b97c15;}
    .stApp button[kind="primary"],.stApp [data-testid="stBaseButton-primary"] {color:white;background:#d92f25;border-color:#ac281e;}
    .stApp button[kind="primary"]:hover,.stApp [data-testid="stBaseButton-primary"]:hover {background:#b92720;color:white;}
    .stApp input,.stApp textarea {color:#073e39!important;background:#f0faf7!important;caret-color:#073e39;}
    .stApp [data-baseweb="select"]>div {background:#e4f5f0;color:#073e39;border-color:#087f74;}
    .stApp [data-baseweb="select"] input {background:transparent!important;}
    .stApp [data-testid="stExpander"] details {background:rgba(185,228,222,.94);border-color:#087f74;}
    .stApp [data-testid="stMetric"] {background:rgba(185,228,222,.95);border-left:4px solid #ffba47;border-radius:8px;padding:12px;}
    .stApp [data-testid="stAlert"] {color:#073e39;}
    .stApp a {color:#073e39;text-decoration:underline;}
    .stApp h1,.stApp h2,.stApp h3,.stApp h4 {
        position:relative;isolation:isolate;display:inline-block;
        padding:.5em .9em .55em .65em;margin-top:.55em;margin-bottom:.55em;
        color:#ffe45c!important;line-height:1.3;max-width:100%;overflow-wrap:anywhere;
        text-shadow:0 1px 1px #651017;
    }
    .stApp h1::before,.stApp h2::before,.stApp h3::before,.stApp h4::before {
        content:"";position:absolute;inset:4% 0;z-index:-1;background:#b51628;
        transform:skewY(-3deg);transform-origin:center;
        box-shadow:inset 0 5px 0 rgba(110,12,25,.22),inset 0 -7px 0 rgba(255,79,65,.2);
        clip-path:polygon(0 25%,5% 9%,9% 23%,14% 2%,20% 18%,27% 1%,34% 14%,40% 0,48% 16%,55% 4%,64% 18%,71% 0,80% 14%,89% 2%,96% 20%,93% 37%,100% 43%,95% 57%,100% 71%,93% 83%,87% 73%,79% 98%,72% 82%,63% 100%,56% 83%,46% 98%,38% 81%,30% 100%,22% 85%,14% 97%,9% 80%,1% 88%,5% 65%,0 51%,6% 39%);
    }
    .stApp h1 *,.stApp h2 *,.stApp h3 *,.stApp h4 * {color:#ffe45c!important;}
    /* Pulsante del menu in alto: trasparente in tutti gli stati. */
    [data-testid="stHeader"] {background:transparent!important;}
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="stSidebarCollapsedControl"] button,
    [data-testid="stSidebarCollapseButton"],
    [data-testid="stSidebarCollapseButton"] button,
    [data-testid="collapsedControl"],
    [data-testid="collapsedControl"] button,
    [data-testid="stExpandSidebarButton"],
    [data-testid="stExpandSidebarButton"]:hover,
    [data-testid="stSidebarCollapsedControl"] button:hover,
    [data-testid="stSidebarCollapseButton"] button:hover {
        background:transparent!important;border-color:transparent!important;
        box-shadow:none!important;color:#073e39!important;
    }
    .stApp [data-testid="stToolbar"] button {background:transparent!important;box-shadow:none!important;}

    </style>""", unsafe_allow_html=True)

    try:
        data = load_data()
    except Exception:
        st.error('Non riesco a leggere il file dati. Per sicurezza non lo sovrascrivo. Controlla il file oppure recupera una copia di backup prima di riavviare.')
        st.stop()

    def commit(message='Dati salvati.'):
        try:
            save_data(data)
        except Exception:
            st.error('Salvataggio non riuscito. Controlla di avere il permesso di scrivere nella cartella dell’app. I dati precedenti restano sul disco.')
            st.stop()
        st.session_state['flash'] = message
        st.rerun()

    def label_player(p):
        return f"#{p['number']} · {p['name']} · {p['role']}" + (' (archiviata)' if not p['active'] else '')

    def label_match(m):
        return f"{date.fromisoformat(m['date']).strftime('%d/%m/%Y')} · {m['opponent']}"

    settings = data.setdefault('settings', {})
    background = settings.get('background')
    background_transparency = settings.get('background_transparency', 15)
    panel_opacity = max(65, settings.get('panel_opacity', 80))
    st.markdown('<style>[data-testid="stMainBlockContainer"]{background:rgba(64,178,168,' + str(panel_opacity / 100) + ');}</style>', unsafe_allow_html=True)
    if background:
        raw = base64.b64decode(background)
        static_dir = APP_DIR / 'static'
        static_dir.mkdir(exist_ok=True)
        background_file = static_dir / 'background.jpg'
        if not background_file.exists() or hashlib.sha256(background_file.read_bytes()).digest() != hashlib.sha256(raw).digest():
            background_file.write_bytes(raw)
        if st.get_option('server.enableStaticServing'):
            digest = hashlib.sha256(raw).hexdigest()[:12]
            alpha = background_transparency / 100
            st.markdown('<style>.stApp{background:linear-gradient(rgba(23,154,138,' + str(alpha) + '),rgba(23,154,138,' + str(alpha) + ')),url("app/static/background.jpg?v=' + digest + '") center/cover fixed;}</style>', unsafe_allow_html=True)
        else:
            st.sidebar.warning('Per mostrare lo sfondo aggiungi la configurazione inclusa e riavvia l’app.')
    players = {p['id']: p for p in data['players']}
    matches = {m['id']: m for m in data['matches']}
    sorted_matches = sorted(data['matches'], key=lambda m: m['date'], reverse=True)
    st.title('🏐 Volley Statistiche')
    st.caption('Solo partite · statistiche individuali e di squadra · salvataggio locale')
    if 'flash' in st.session_state:
        st.success(st.session_state.pop('flash'))
    page = st.sidebar.radio('Sezioni', ['Panoramica', 'Rosa', 'Partite', 'Rilevazione live', 'Analisi e confronti', 'Backup e impostazioni'])
    st.sidebar.info(data['team'])
    st.sidebar.caption('Nessuna sezione allenamenti. Non sono richieste chiavi API.')

    if page == 'Rosa':
        st.header('Rosa')
        with st.expander('Aggiungi giocatrice', expanded=not data['players']):
            with st.form('add_player', clear_on_submit=True):
                name = st.text_input('Nome e cognome')
                number = st.number_input('Numero di maglia', 0, 99, 1)
                role = st.selectbox('Ruolo', ROLES)
                submitted = st.form_submit_button('Aggiungi')
            if submitted:
                if not name.strip():
                    st.warning('Inserisci il nome della giocatrice.')
                elif any(p['active'] and p['number'] == number for p in data['players']):
                    st.warning('Questo numero di maglia è già assegnato a una giocatrice attiva.')
                else:
                    data['players'].append({'id': uid(), 'name': name.strip(), 'number': int(number), 'role': role, 'active': True})
                    commit('Giocatrice aggiunta.')
        if data['players']:
            st.dataframe(pd.DataFrame([{'Nome': p['name'], 'Maglia': p['number'], 'Ruolo': p['role'], 'Stato': 'Attiva' if p['active'] else 'Archiviata'} for p in data['players']]), hide_index=True, use_container_width=True)
            pid = st.selectbox('Modifica una giocatrice', list(players), format_func=lambda x: label_player(players[x]))
            p = players[pid]
            with st.form('edit_player_' + pid):
                name = st.text_input('Nome', p['name'])
                number = st.number_input('Maglia', 0, 99, p['number'])
                role = st.selectbox('Ruolo', ROLES, index=ROLES.index(p['role']))
                active = st.checkbox('Giocatrice attiva', p['active'])
                submit = st.form_submit_button('Salva modifiche')
            if submit:
                if not name.strip():
                    st.warning('Il nome non può essere vuoto.')
                elif active and any(q['id'] != pid and q['active'] and q['number'] == number for q in data['players']):
                    st.warning('Numero già assegnato a un’altra giocatrice attiva.')
                else:
                    if role != p['role'] and any(pid in c.values() for m in data['matches'] for c in m.get('courts', {}).values()):
                        st.warning('Rimuovi la giocatrice dalle formazioni prima di cambiarne il ruolo.')
                        st.stop()
                    p.update(name=name.strip(), number=int(number), role=role, active=active)
                    commit('Scheda aggiornata; lo storico delle azioni è conservato.')
            st.caption('Archivia una giocatrice togliendo la spunta “attiva”: resta nei confronti e nello storico.')
            used = any(a['player_id'] == pid for a in data['actions']) or any(pid in c.values() for m in data['matches'] for c in m.get('courts', {}).values()) or any(pid in links.values() for m in data['matches'] for links in m.get('libero_replacements', {}).values())
            with st.expander('Eliminazione definitiva'):
                if used:
                    st.info('Questa giocatrice ha azioni registrate: per conservarne lo storico puoi archiviarla, non eliminarla.')
                else:
                    confirm = st.checkbox('Confermo di voler eliminare questa giocatrice', key='delp_' + pid)
                    if st.button('Elimina definitivamente', disabled=not confirm, key='delpb_' + pid):
                        data['players'] = [q for q in data['players'] if q['id'] != pid]
                        commit('Giocatrice eliminata.')

    elif page == 'Partite':
        st.header('Partite e punteggi')
        with st.expander('Nuova partita', expanded=not matches):
            with st.form('new_match', clear_on_submit=True):
                opponent = st.text_input('Avversaria')
                match_date = st.date_input('Data', date.today())
                competition = st.text_input('Competizione / giornata (facoltativo)')
                add = st.form_submit_button('Crea partita')
            if add:
                if not opponent.strip():
                    st.warning('Inserisci il nome dell’avversaria.')
                else:
                    data['matches'].append({'id': uid(), 'opponent': opponent.strip(), 'date': match_date.isoformat(), 'competition': competition.strip(), 'notes': '', 'sets': [{'us': 0, 'them': 0, 'played': False} for _ in range(5)]})
                    commit('Partita creata. Puoi iniziare la rilevazione live.')
        if not matches:
            st.info('Crea la prima partita.')
            return
        mid = st.selectbox('Seleziona partita', [m['id'] for m in sorted_matches], format_func=lambda x: label_match(matches[x]))
        m = matches[mid]
        with st.form('edit_match_' + mid):
            opponent = st.text_input('Avversaria', m['opponent'])
            match_date = st.date_input('Data partita', date.fromisoformat(m['date']))
            competition = st.text_input('Competizione / giornata', m['competition'])
            notes = st.text_area('Note della partita', m['notes'])
            st.caption('Spunta “Concluso” solo quando il punteggio è definitivo. La rilevazione live aggiorna punti nostri ed errori punto; qui puoi completare o correggere il tabellone.')
            sets = []
            for i, s in enumerate(m['sets'], 1):
                c1, c2, c3 = st.columns(3)
                us = c1.number_input(f'Set {i} · Noi', 0, 100, s['us'], key=f'us_{mid}_{i}')
                them = c2.number_input(f'Set {i} · Avversaria', 0, 100, s['them'], key=f'them_{mid}_{i}')
                played = c3.checkbox(f'Set {i} concluso', s['played'], key=f'played_{mid}_{i}')
                sets.append({'us': int(us), 'them': int(them), 'played': played})
            save = st.form_submit_button('Salva partita e punteggi')
        if save:
            invalid = False
            for i, s in enumerate(sets, 1):
                target = 15 if i == 5 else 25
                if s['played'] and (max(s['us'], s['them']) < target or abs(s['us'] - s['them']) < 2):
                    invalid = True
            if not opponent.strip():
                st.warning('Il nome dell’avversaria non può essere vuoto.')
            elif invalid:
                st.warning('Un set concluso deve avere almeno 25 punti (15 nel quinto) e almeno due punti di vantaggio. Lascia non conclusi i set ancora in corso.')
            elif any(sets[i]['played'] and not sets[i-1]['played'] for i in range(1, 5)):
                st.warning('Concludi i set in ordine: non puoi saltare un set precedente.')
            else:
                m.update(opponent=opponent.strip(), date=match_date.isoformat(), competition=competition.strip(), notes=notes, sets=sets)
                commit('Partita aggiornata.')
        st.metric('Risultato dei set conclusi', match_result(m))
        with st.expander('Elimina partita e tutte le sue azioni'):
            confirm = st.checkbox('Confermo di voler eliminare la partita e le statistiche associate', key='delm_' + mid)
            if st.button('Elimina definitivamente la partita', disabled=not confirm, key='delmb_' + mid):
                data['matches'] = [q for q in data['matches'] if q['id'] != mid]
                data['actions'] = [a for a in data['actions'] if a['match_id'] != mid]
                commit('Partita e azioni associate eliminate.')

    elif page == 'Rilevazione live':
        st.header('Rilevazione live')
        if not matches:
            st.info('Crea prima una partita nella sezione Partite.')
            return
        mid = st.selectbox('Partita', [m['id'] for m in sorted_matches], format_func=lambda x: label_match(matches[x]), key='live_match')
        set_no = st.radio('Set dell’azione', range(1, 6), horizontal=True, key='live_set_' + mid)
        m = matches[mid]
        court = court_for(m, set_no)
        active = [p for p in data['players'] if p['active']]
        links = libero_links(m, set_no)
        # Migrazione: un libero già presente in prima linea viene tolto senza
        # inventare la titolare, se la versione precedente non aveva il legame.
        invalid_libero = False
        for z in ('2', '3', '4'):
            if court[z] and players[court[z]]['role'] == 'Libero':
                remove_player(m, set_no, z)
                invalid_libero = True
        if invalid_libero:
            commit('Libero rimosso dalla prima linea. Controlla e completa la formazione.')
        serving = service_for(m, set_no)
        service_label = 'Noi in battuta' if serving else 'Noi in ricezione'
        st.info('Servizio attuale: ' + service_label)
        service_choice = st.radio('Chi serve prima della prossima azione?', ['Noi in ricezione', 'Noi in battuta'], index=1 if serving else 0, horizontal=True, key='service_choice_' + mid + str(set_no) + str(serving))
        if (service_choice == 'Noi in battuta') != serving:
            m['service'][str(set_no)] = service_choice == 'Noi in battuta'
            commit('Stato del servizio aggiornato, senza ruotare.')
        st.caption('Se siamo già in battuta, il punto vinto NON ruota. Se siamo in ricezione, il punto vinto ruota antiorario e ci porta in battuta. Direzione antioraria mantenuta come richiesto; quella regolamentare è oraria.')
        st.markdown("""<style>
        .st-key-court {background:repeating-linear-gradient(90deg,rgba(166,120,65,.05) 0,rgba(166,120,65,.05) 2px,transparent 2px,transparent 38px),#e4ca9d;border:5px solid #fff;outline:10px solid #c72586;border-radius:4px;padding:18px 12px 12px;}
        .st-key-court [data-testid="stButton"] {display:flex;justify-content:center;}
        .st-key-court [data-testid="stButton"] button {border-radius:50%;width:76px;height:76px;min-height:76px;background:#f5502f;color:white;border:4px solid white;box-shadow:0 2px 5px #0c6e65;}
        .st-key-court [class*="st-key-libero_"] button {background:#79dbff !important;color:#102c46 !important;}
        .st-key-bench_circle button {border-radius:50%;width:68px;height:68px;background:#f5502f;color:white;border:3px solid white;}
        .st-key-bench_circle [class*="st-key-libero_"] button {background:#79dbff !important;color:#102c46 !important;}
        .st-key-court [data-testid="stButton"] button p {font-size:25px;font-weight:800;}
        .st-key-court [data-testid="stButton"] button:hover {background:#dd3d23;color:white;border-color:#ffe068;}
        .st-key-court [data-testid="stCaptionContainer"] {text-align:center;color:#073e39;}
        @media(max-width:600px){.st-key-court [data-testid="stButton"] button{width:56px;height:56px;min-height:56px;}}
        </style>""", unsafe_allow_html=True)

        def record_action(pid, skill, outcome):
            side = point_side(skill, outcome)
            if side:
                if side == 'us' and any(v is None for v in court.values()):
                    st.warning('Completa le sei posizioni prima di registrare un punto vinto.')
                    return
                if m['sets'][set_no-1][side] >= 100:
                    st.warning('Il punteggio ha raggiunto il limite consentito.')
                    return
            action = {'id': uid(), 'match_id': mid, 'set': int(set_no), 'player_id': pid,
                      'skill': skill, 'outcome': outcome,
                      'created': datetime.now().isoformat(timespec='seconds')}
            apply_live_event(m, action)
            data['actions'].append(action)
            st.session_state.pop('court_dialog', None)
            message = f'{skill}: {outcome} registrato.'
            if action['rotated']:
                message += ' Punto nostro: rotazione antioraria e passaggio in battuta.'
            elif side == 'us':
                message += ' Punto nostro: restiamo in battuta, senza rotazione.'
            elif side == 'them':
                message += ' Punto avversario: siamo in ricezione, senza rotazione.'
            commit(message)

        @st.dialog('Registra il fondamentale')
        def action_window(pid):
            st.subheader(label_player(players[pid]))
            state = st.session_state.get('court_dialog', {})
            selected_skill = state.get('skill')
            if selected_skill is None:
                st.write('1. Scegli il fondamentale')
                columns = st.columns(2)
                for i, fundamental in enumerate(k for k in OUTCOMES if k != 'Altro'):
                    if columns[i % 2].button(fundamental, key='dialog_skill_' + fundamental, use_container_width=True):
                        st.session_state['court_dialog'] = {'player': pid, 'skill': fundamental, 'match': mid, 'set': set_no}
                        st.rerun(scope='fragment')
            else:
                st.write('2. Scegli l’esito · ' + selected_skill)
                columns = st.columns(2)
                for i, outcome in enumerate(OUTCOMES[selected_skill]):
                    if columns[i % 2].button(outcome, key='dialog_result_' + selected_skill + outcome, use_container_width=True, type='primary'):
                        record_action(pid, selected_skill, outcome)
                if st.button('← Torna ai fondamentali'):
                    st.session_state['court_dialog']['skill'] = None
                    st.rerun(scope='fragment')
            st.caption('I punti nostri ruotano solo se eravamo in ricezione. Gli errori punto assegnano un punto avversario e ci portano in ricezione. Le difese negative non assegnano automaticamente un punto.')

        field, bench = st.columns([3, 2])
        with field:
            current_score = m['sets'][set_no-1]
            st.subheader(f"Set {set_no} · Noi {current_score['us']} – {current_score['them']} Avversaria")
            clicked_pid = None
            with st.container(key='court'):
                st.markdown('<div style="border-bottom:6px double #fff;text-align:center;font-weight:bold;color:#073e39;padding-bottom:8px;margin-bottom:14px">RETE · AVVERSARIA</div>', unsafe_allow_html=True)
                for row in [('4', '3', '2'), ('5', '6', '1')]:
                    columns = st.columns(3)
                    for column, position in zip(columns, row):
                        with column:
                            pid = court[position]
                            circle_text = str(players[pid]['number']) if pid else '+'
                            with st.container(key=('libero_' if pid and players[pid]['role'] == 'Libero' else 'normal_') + mid + str(set_no) + position):
                                if st.button(circle_text, key=f'circle_{mid}_{set_no}_{position}', help=f"Zona {position}: " + (players[pid]['name'] if pid else 'Posizione vuota'), disabled=pid is None):
                                    clicked_pid = pid
                            st.caption('Zona ' + position + (' · ' + players[pid]['name'] if pid else ' · libera'))
                    if row[0] == '4':
                        st.markdown('<div style="border-top:2px solid white;margin:18px 0"></div>', unsafe_allow_html=True)
            st.caption('Vista dalla nostra metà campo. Percorso antiorario: 4 → 5 → 6 → 1 → 2 → 3 → 4.')
            if st.button('Punto nostro non attribuito', key='unassigned_win_' + mid, use_container_width=True):
                record_action(None, 'Altro', 'Punto squadra')
            if st.button('Punto avversario non attribuito', key='unassigned_loss_' + mid, use_container_width=True):
                record_action(None, 'Altro', 'Errore squadra')
            st.caption('Non duplicare punti già registrati tramite un fondamentale. Il punto avversario non attribuito è contato come errore squadra generico.')
            with st.expander('Correzione manuale della posizione e del punteggio'):
                st.caption('La rotazione manuale non registra punti né statistiche.')
                left, right = st.columns(2)
                if left.button('↶ Ruota antiorario', key='manual_ccw_' + mid):
                    rotate_court(court, 1, links)
                    commit('Formazione ruotata senza registrare punti.')
                if right.button('↷ Ruota orario', key='manual_cw_' + mid):
                    rotate_court(court, -1, links)
                    commit('Formazione ruotata senza registrare punti.')
                with st.form('live_score_' + mid + str(set_no)):
                    us = st.number_input('Punti noi', 0, 100, current_score['us'])
                    them = st.number_input('Punti avversaria', 0, 100, current_score['them'])
                    if st.form_submit_button('Correggi tabellone senza ruotare'):
                        current_score.update(us=int(us), them=int(them), played=False)
                        commit('Tabellone aggiornato; formazione invariata.')
        with bench:
            st.subheader('Giocatrici da inserire')
            position = st.selectbox('Posizione da occupare / sostituire', ['4', '3', '2', '5', '6', '1'], format_func=lambda x: 'Zona ' + x, key='insert_position_' + mid + str(set_no))
            st.caption('Scegli la zona, poi premi “Inserisci” accanto alla giocatrice. Se la zona è occupata, la giocatrice precedente torna in panchina.')
            with st.container(key='bench_circle'):
                bench_players = [p for p in active if p['id'] not in court.values()]
                columns = st.columns(3)
                for i, p in enumerate(bench_players):
                    with columns[i % 3]:
                        with st.container(key=('libero_' if p['role'] == 'Libero' else 'normal_') + 'bench_' + p['id']):
                            if st.button(str(p['number']), key=f"insert_{mid}_{set_no}_{p['id']}", help=label_player(p)):
                                try:
                                    place_player(m, set_no, p['id'], position, players)
                                except ValueError as error:
                                    st.warning(str(error))
                                else:
                                    commit('Giocatrice inserita in zona ' + position + '.')
                        st.caption(p['name'] + (' · Libero' if p['role'] == 'Libero' else ''))
                        if p['id'] in links.values():
                            st.caption('Sostituita dal libero')
            st.caption('Libero azzurro: solo zone 1, 5, 6. Inserisci prima la titolare da sostituire. Quando arriva in prima linea rientra automaticamente la titolare.')
            if not active:
                st.info('Aggiungi le giocatrici nella sezione Rosa.')
            if court[position] and st.button('Libera la zona selezionata', key='clear_position_' + mid):
                remove_player(m, set_no, position)
                commit('Libero uscito con rientro titolare, oppure zona liberata.')
            if set_no > 1 and st.button('Copia formazione dal set precedente', key='copy_court_' + mid):
                previous = court_for(m, set_no - 1)
                if any(court.values()):
                    st.warning('Libera le zone del set attuale prima di copiarne la formazione.')
                else:
                    m['courts'][str(set_no)] = dict(previous)
                    m.setdefault('libero_replacements', {})[str(set_no)] = dict(libero_links(m, set_no - 1))
                    commit('Formazione del set precedente copiata.')
        with st.expander('↔ Sostituzioni trascinando i cerchi', expanded=False):
            st.caption('Trascina un cerchio dalla panchina alla zona desiderata. Puoi anche scambiare due giocatrici non libere in campo. I fondamentali si registrano cliccando sui cerchi del campo sopra.')
            try:
                from streamlit_sortables import sort_items
            except ImportError:
                st.warning('Per abilitare il trascinamento aggiorna le dipendenze con requirements.txt. Puoi intanto usare i cerchi laterali.')
            else:
                allowed = [p for p in data['players'] if p['active'] or p['id'] in court.values()]
                tokens = {p['id']: str(p['number']) for p in allowed}
                if len(set(tokens.values())) != len(tokens):
                    tokens = {p['id']: str(p['number']) + ' · ' + p['id'][:4] for p in allowed}
                reverse = {token: pid for pid, token in tokens.items()}
                zones = ['4', '3', '2', '5', '6', '1']
                groups = [{'header': 'Zona ' + z, 'items': [tokens[court[z]]] if court[z] else []} for z in zones]
                groups.append({'header': 'Panchina', 'items': [tokens[p['id']] for p in allowed if p['id'] not in court.values()]})
                styles = """.sortable-component {display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) minmax(150px,1.4fr);gap:8px;background:#c72586;padding:15px;border:3px solid white;}
                .sortable-container {margin:0!important;padding:8px;border:2px solid white;min-height:125px;background:#e4ca9d;}
                .sortable-container:nth-child(4){grid-row:2;grid-column:1;}
                .sortable-container:nth-child(5){grid-row:2;grid-column:2;}
                .sortable-container:nth-child(6){grid-row:2;grid-column:3;}
                .sortable-container:nth-child(7){grid-column:4;grid-row:1 / span 2;background:#40b2a8;}
                .sortable-container-body {min-height:80px;display:flex;flex-wrap:wrap;justify-content:center;gap:8px;}
                .sortable-container-header {color:#073e39;font-size:14px;font-weight:bold;text-align:center;}
                .sortable-item,.sortable-item:hover{box-sizing:border-box;display:flex;align-items:center;justify-content:center;width:62px;height:62px;border-radius:50%;background:#f5502f;color:white;font-size:22px;font-weight:bold;border:3px solid white;cursor:grab;padding:4px;}
                """
                for lib in [p for p in allowed if p['role'] == 'Libero']:
                    for idx, group in enumerate(groups, 1):
                        for itemidx, token in enumerate(group['items'], 1):
                            if token == tokens[lib['id']]:
                                styles += f'.sortable-container:nth-child({idx}) .sortable-item:nth-child({itemidx})' + '{background:#79dbff!important;color:#102c46!important;}'
                fingerprint = hashlib.sha256(json.dumps(groups, sort_keys=True).encode()).hexdigest()[:16]
                dragged = sort_items(groups, multi_containers=True, custom_style=styles, key='drag_' + mid + str(set_no) + fingerprint + str(st.session_state.get('drag_revision', 0)))
                if dragged != groups:
                    try:
                        if not isinstance(dragged, list) or len(dragged) != 7:
                            raise ValueError('Spostamento non valido.')
                        flat = [t for group in dragged for t in group['items']]
                        if sorted(flat) != sorted(reverse):
                            raise ValueError('Spostamento incompleto: riprova.')
                        original_locations = {t: i for i, group in enumerate(groups) for t in group['items']}
                        moved = [(reverse[t], i) for i, group in enumerate(dragged) for t in group['items'] if original_locations[t] != i]
                        if len(moved) != 1:
                            raise ValueError('Trascina una sola giocatrice alla volta.')
                        pid, target = moved[0]
                        if target == 6:
                            source = next(z for z, value in court.items() if value == pid)
                            remove_player(m, set_no, source)
                        else:
                            place_player(m, set_no, pid, zones[target], players)
                    except (ValueError, KeyError, TypeError) as error:
                        st.session_state['drag_revision'] = st.session_state.get('drag_revision', 0) + 1
                        st.session_state['drag_warning'] = str(error)
                        st.rerun()
                    else:
                        commit('Sostituzione tramite trascinamento salvata.')
                if 'drag_warning' in st.session_state:
                    st.warning(st.session_state.pop('drag_warning'))
        if clicked_pid:
            st.session_state['court_dialog'] = {'player': clicked_pid, 'skill': None, 'match': mid, 'set': set_no}
            action_window(clicked_pid)
        actions = [a for a in data['actions'] if a['match_id'] == mid]
        set_actions = [a for a in actions if a['set'] == set_no]
        stats = statistics(set_actions)
        c1, c2, c3 = st.columns(3)
        c1.metric('Azioni nel set', len(set_actions))
        c2.metric('Punti rilevati nel set', stats['Punti rilevati'])
        c3.metric('Errori / murati nel set', stats['Errori / attacchi murati'])
        st.caption('Il tabellone si aggiorna per punti nostri ed errori punto. Rotazione solo sul punto nostro da ricezione. Gli altri esiti non aggiornano il tabellone.')
        if actions:
            last = actions[-1]
            who = players[last['player_id']]['name'] if last['player_id'] else 'Squadra'
            st.info(f"Ultima azione della partita · set {last['set']} · {who} · {last['skill']} · {last['outcome']}")
            confirm = st.checkbox('Confermo di voler annullare l’ultima azione della partita', key='undo_' + last['id'])
            if st.button('Annulla ultima azione', disabled=not confirm, key='undob_' + last['id']):
                revert_live_event(m, last)
                data['actions'] = [a for a in data['actions'] if a['id'] != last['id']]
                commit('Ultima azione annullata.')
        with st.expander('Registro azioni: modifica o elimina'):
            st.caption('Correggere vecchi punti compensa punteggio e rotazione, ma non ricostruisce i rally o le sostituzioni successivi. Verifica formazione e servizio dopo modifiche storiche.')
            visible = [a for a in actions if a['set'] == set_no]
            if not visible:
                st.info('Nessuna azione in questo set.')
            else:
                rows = [{'Ora': a['created'][11:19], 'Set': a['set'], 'Giocatrice': players[a['player_id']]['name'] if a['player_id'] else 'Squadra', 'Fondamentale': a['skill'], 'Esito': a['outcome']} for a in reversed(visible)]
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
                aids = {a['id']: a for a in visible}
                def action_label(x):
                    a = aids[x]
                    return f"{a['created'][11:19]} · {players[a['player_id']]['name'] if a['player_id'] else 'Squadra'} · {a['skill']} · {a['outcome']} · {x[:6]}"
                aid = st.selectbox('Azione da correggere', list(reversed(aids)), format_func=action_label, key='choose_action_' + mid)
                a = aids[aid]
                new_skill = st.selectbox('Fondamentale corretto', list(OUTCOMES), index=list(OUTCOMES).index(a['skill']), key='correct_skill_' + aid)
                options = OUTCOMES[new_skill]
                new_outcome = st.selectbox('Esito corretto', options, index=options.index(a['outcome']) if a['outcome'] in options else 0, key='correct_outcome_' + aid + new_skill)
                new_pid = None
                if new_skill != 'Altro':
                    if not players:
                        st.warning('Aggiungi una giocatrice prima di attribuire questo fondamentale.')
                        return
                    all_pids = list(players)
                    new_pid = st.selectbox('Giocatrice corretta', all_pids, index=all_pids.index(a['player_id']) if a['player_id'] in all_pids else 0, format_func=lambda x: label_player(players[x]), key='correct_player_' + aid)
                new_set = st.number_input('Set corretto', 1, 5, a['set'], key='correct_set_' + aid)
                if st.button('Salva correzione', key='correct_save_' + aid):
                    side = point_side(new_skill, new_outcome)
                    if side and (m['sets'][int(new_set)-1][side] >= 100 or (side == 'us' and any(v is None for v in court_for(m, int(new_set)).values()))):
                        st.warning('Verifica punteggio e formazione del set prima di attribuire il punto.')
                        st.stop()
                    old_set = a['set']
                    latest_in_set = next((q['id'] for q in reversed(actions) if q['set'] == old_set), None) == aid
                    same_effect = (old_set == int(new_set) and point_side(a['skill'], a['outcome']) == side)
                    if a.get('live_version') == 2 and not same_effect:
                        before = a.get('service_before', False) if old_set == int(new_set) else service_for(m, int(new_set))
                        revert_live_event(m, a, restore_service=latest_in_set)
                        a.update(skill=new_skill, outcome=new_outcome, player_id=new_pid, set=int(new_set))
                        current_service = service_for(m, int(new_set))
                        apply_live_event(m, a, before=before)
                        if not latest_in_set:
                            m['service'][str(int(new_set))] = current_service
                    else:
                        a.update(skill=new_skill, outcome=new_outcome, player_id=new_pid, set=int(new_set))
                    commit('Azione corretta. Le statistiche sono state ricalcolate.')
                confirm = st.checkbox('Confermo di voler eliminare questa azione', key='dela_' + aid)
                if st.button('Elimina azione', disabled=not confirm, key='delab_' + aid):
                    latest_in_set = next((q['id'] for q in reversed(actions) if q['set'] == a['set']), None) == aid
                    revert_live_event(m, a, restore_service=latest_in_set)
                    data['actions'] = [q for q in data['actions'] if q['id'] != aid]
                    commit('Azione eliminata.')

    elif page in ('Panoramica', 'Analisi e confronti'):
        st.header('Panoramica della squadra' if page == 'Panoramica' else 'Analisi e confronti')
        if not matches:
            st.info('Inizia dalla Rosa, poi crea una partita. Le statistiche compariranno dopo le prime azioni.')
            return
        selection = st.multiselect('Partite da analizzare (nessuna selezione = tutte)', [m['id'] for m in sorted_matches], format_func=lambda x: label_match(matches[x]), key='analysis_matches_' + page)
        chosen = set(selection or matches.keys())
        set_filter = st.selectbox('Filtra per set', ['Tutti', 1, 2, 3, 4, 5], key='analysis_set_' + page)
        actions = [a for a in data['actions'] if a['match_id'] in chosen and (set_filter == 'Tutti' or a['set'] == set_filter)]
        totals = statistics(actions)
        cols = st.columns(4)
        for col, key in zip(cols, ['Punti rilevati', 'Ace', 'Muri punto', 'Errori / attacchi murati']):
            col.metric(key, totals[key])
        st.caption('Punti rilevati ≠ punteggio ufficiale: dipendono dalle azioni inserite. I confronti mostrano volumi e percentuali, non una classifica assoluta del valore delle giocatrici.')
        rows = []
        for p in data['players']:
            pa = [a for a in actions if a['player_id'] == p['id']]
            rows.append({'Giocatrice': p['name'], 'Maglia': p['number'], 'Ruolo': p['role'], **statistics(pa)})
        if rows:
            summary_keys = ['Giocatrice', 'Maglia', 'Ruolo', 'Azioni', 'Punti rilevati', 'Ace', 'Punti attacco', 'Muri punto', 'Ricezione positiva %', 'Efficienza ricezione %', 'Efficienza battuta %', 'Efficienza muro %', 'Efficienza attacco %', 'Errori / attacchi murati']
            st.subheader('Riepilogo individuale')
            st.dataframe(pd.DataFrame(rows)[summary_keys], hide_index=True, use_container_width=True)
            st.download_button('Esporta statistiche individuali CSV', csv_bytes(rows), 'statistiche_giocatrici.csv', 'text/csv')
        st.subheader('Statistiche di squadra')
        st.dataframe(pd.DataFrame([{'Indicatore': k, 'Valore': v if v is not None else '—'} for k, v in totals.items()]).astype(str), hide_index=True, use_container_width=True)
        st.download_button('Esporta statistiche squadra CSV', csv_bytes([totals]), 'statistiche_squadra.csv', 'text/csv')
        match_rows = [{'Data': m['date'], 'Avversaria': m['opponent'], 'Competizione': m['competition'], 'Risultato set': match_result(m), 'Punti rilevati': statistics([a for a in actions if a['match_id'] == m['id']])['Punti rilevati']} for m in sorted_matches if m['id'] in chosen]
        st.subheader('Partite selezionate')
        st.dataframe(pd.DataFrame(match_rows), hide_index=True, use_container_width=True)
        if page == 'Analisi e confronti':
            if players:
                comparison = st.multiselect('Giocatrici da confrontare', list(players), default=list(players)[:min(3, len(players))], format_func=lambda x: label_player(players[x]))
                compare_rows = [{'Giocatrice': label_player(players[p]), **statistics([a for a in actions if a['player_id'] == p])} for p in comparison]
                if compare_rows:
                    metric = st.selectbox('Indicatore del confronto', list(totals))
                    st.bar_chart(pd.DataFrame(compare_rows).set_index('Giocatrice')[[metric]])
                    st.dataframe(pd.DataFrame(compare_rows), hide_index=True, use_container_width=True)
                trend_player = st.selectbox('Andamento nel tempo', [None] + list(players), format_func=lambda x: 'Intera squadra' if x is None else label_player(players[x]))
                trend_metric = st.selectbox('Indicatore dell’andamento', list(totals), index=list(totals).index('Efficienza attacco %'))
                trend = []
                for m in sorted([m for m in data['matches'] if m['id'] in chosen], key=lambda m: m['date']):
                    aa = [a for a in actions if a['match_id'] == m['id'] and (trend_player is None or a['player_id'] == trend_player)]
                    trend.append({'Partita': label_match(m) + ' · ' + m['id'][:6], trend_metric: statistics(aa)[trend_metric]})
                st.line_chart(pd.DataFrame(trend).set_index('Partita'))
            raw = [{'Data partita': matches[a['match_id']]['date'], 'Avversaria': matches[a['match_id']]['opponent'], 'Set': a['set'], 'Giocatrice': players[a['player_id']]['name'] if a['player_id'] else 'Squadra', 'Fondamentale': a['skill'], 'Esito': a['outcome'], 'Registrata': a['created']} for a in actions]
            if raw:
                st.download_button('Esporta registro azioni CSV', csv_bytes(raw), 'registro_azioni.csv', 'text/csv')
        with st.expander('Come si leggono le statistiche'):
            st.markdown('''- **Ace %** = ace / battute × 100.
- **Ricezione positiva %** = (perfette + positive) / ricezioni × 100.
- **Ricezione perfetta %** = perfette / ricezioni × 100.
- **Efficienza ricezione %** = (ricezioni perfette − errori di ricezione) / tutte le ricezioni × 100. Le positive e negative sono incluse nel totale ma non nel numeratore.
- **Efficienza battuta %** = (ace − errori di battuta) / tutte le battute × 100.
- **Efficienza muro %** = (muri punto − errori muro) / tutte le azioni muro rilevate × 100, compresi i tocchi utili. Non misura i tentativi di muro non registrati.
- Queste sono le definizioni adottate nell’app; le convenzioni possono variare tra sistemi di rilevazione. Le efficienze possono essere negative.
- **Attacco vincente %** = punti in attacco / attacchi × 100.
- **Efficienza attacco %** = (punti − errori − attacchi murati) / attacchi × 100. Può essere negativa.
- **Difesa positiva %** = difese positive / difese × 100.
- **Errori / attacchi murati** somma errori di battuta, ricezione, attacco, muro, attacchi murati ed errori squadra. Non comprende automaticamente le difese negative.
- **Punti rilevati** somma ace, attacchi punto, muri punto e altri punti squadra. Non inserire lo stesso punto anche in “Altro”.
- **— / valore vuoto** significa che non ci sono tentativi: non è uno 0%.
- I valori sono riferiti alle partite e ai set selezionati; non rappresentano statistiche complete se alcune azioni non sono state rilevate.''')

    else:
        st.header('Backup e impostazioni')
        with st.form('team_settings'):
            name = st.text_input('Nome squadra', data['team'])
            submitted = st.form_submit_button('Salva nome')
        if submitted:
            if name.strip():
                data['team'] = name.strip()
                commit('Nome squadra aggiornato.')
            else:
                st.warning('Inserisci il nome della squadra.')
        st.subheader('Immagine di sfondo')
        st.caption('Carica JPG, PNG o WEBP. L’immagine e le regolazioni vengono salvate e incluse nei backup.')
        st.subheader('Regola trasparenza e leggibilità')
        transparency = st.slider('Trasparenza dello sfondo (%)', 0, 100, background_transparency,
                                 help='0%: foto pienamente visibile. 100%: foto nascosta dal colore verde petrolio.', key='background_transparency_control')
        panels = st.slider('Opacità dei pannelli turchesi (%)', 65, 100, panel_opacity,
                           help='Valori bassi: la foto si vede di più anche dietro i contenuti. 100%: pannelli turchesi completamente coprenti.', key='panel_opacity_control')
        if transparency != background_transparency or panels != panel_opacity:
            settings['background_transparency'] = int(transparency)
            settings['panel_opacity'] = int(panels)
            commit('Trasparenza aggiornata e salvata.')
        st.caption('Le regolazioni si applicano automaticamente quando rilasci il cursore. Per una foto più evidente diminuisci entrambe le percentuali. I pannelli restano almeno al 65% per aiutare la lettura.')
        image_upload = st.file_uploader('Scegli lo sfondo', type=['jpg', 'jpeg', 'png', 'webp'], key='background_upload')
        if image_upload and st.button('Applica immagine di sfondo'):
            try:
                if image_upload.size > 10 * 1024 * 1024:
                    raise ValueError('L’immagine deve essere inferiore a 10 MB.')
                from PIL import Image, ImageOps
                with Image.open(io.BytesIO(image_upload.getvalue())) as im:
                    im = ImageOps.exif_transpose(im).convert('RGB')
                    im.thumbnail((2000, 2000))
                    buffer = io.BytesIO()
                    im.save(buffer, 'JPEG', quality=85)
                settings['background'] = base64.b64encode(buffer.getvalue()).decode('ascii')
            except Exception:
                st.warning('Immagine non valida o troppo grande. Scegli un JPG, PNG o WEBP inferiore a 10 MB.')
            else:
                commit('Sfondo salvato.')
        if background:
            st.image(base64.b64decode(background), width=300)
            if st.button('Rimuovi sfondo'):
                settings.pop('background', None)
                commit('Sfondo rimosso.')
        st.subheader('Scarica un backup completo')
        st.download_button('Scarica backup JSON', json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'), f'volley_backup_{date.today().isoformat()}.json', 'application/json')
        st.info('Ogni modifica viene salvata automaticamente. Prima del salvataggio viene conservata anche una copia dello stato precedente. Scarica periodicamente un backup completo e conservalo altrove.')
        if BACKUP_FILE.exists():
            st.download_button('Scarica la copia precedente', BACKUP_FILE.read_bytes(), 'volley_copia_precedente.json', 'application/json')
        st.subheader('Ripristina un backup')
        st.warning('Il ripristino SOSTITUISCE i dati attuali: non li unisce. Scarica prima un backup dei dati attuali.')
        uploaded = st.file_uploader('Seleziona un backup JSON di questa app', type=['json'])
        if uploaded:
            try:
                imported = validate_data(json.loads(uploaded.getvalue().decode('utf-8-sig')))
            except Exception:
                st.error('Questo file non è un backup valido e compatibile. Nessun dato è stato modificato.')
            else:
                st.write(f"Backup: {imported['team']} · {len(imported['players'])} giocatrici · {len(imported['matches'])} partite · {len(imported['actions'])} azioni")
                confirm = st.checkbox('Confermo di voler sostituire i dati attuali con questo backup')
                if st.button('Ripristina definitivamente', disabled=not confirm):
                    data = imported
                    commit('Backup ripristinato.')
        st.caption('Questa app usa un file dati separato e non modifica i dati dell’app allenamenti. Pensata per un solo operatore alla volta; non per modifiche simultanee da più dispositivi.')


if __name__ == '__main__':
    main()
