"""Volley Statistiche — app locale per partite, senza allenamenti.
Avvio: python -m streamlit run statistiche_pallavolo.py
"""
from pathlib import Path
from datetime import datetime, date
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
        'Attacchi': attack, 'Punti attacco': kills, 'Errori attacco': attack_errors, 'Attacchi murati': blocked,
        'Attacco vincente %': percent(kills, attack), 'Efficienza attacco %': percent(kills - attack_errors - blocked, attack),
        'Azioni muro': block, 'Muri punto': blocks, 'Tocchi utili muro': c['Muro', 'Tocco utile'],
        'Errori muro': c['Muro', 'Errore'], 'Difese': defense, 'Difese positive': c['Difesa', 'Positiva'],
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


def main():
    import streamlit as st
    import pandas as pd

    st.set_page_config(page_title='Volley Statistiche', page_icon='🏐', layout='wide')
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
                    p.update(name=name.strip(), number=int(number), role=role, active=active)
                    commit('Scheda aggiornata; lo storico delle azioni è conservato.')
            st.caption('Archivia una giocatrice togliendo la spunta “attiva”: resta nei confronti e nello storico.')
            used = any(a['player_id'] == pid for a in data['actions'])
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
            st.caption('Spunta “Concluso” solo quando il punteggio è definitivo. I punteggi sono inseriti manualmente e non ricavati dalle azioni.')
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
        active = [p for p in data['players'] if p['active']]
        skill = st.radio('Fondamentale', list(OUTCOMES), horizontal=True, key='live_skill_' + mid)
        pid = None
        if skill != 'Altro':
            if not active:
                st.info('Aggiungi almeno una giocatrice attiva nella sezione Rosa.')
                return
            pid = st.selectbox('Giocatrice', [p['id'] for p in active], format_func=lambda x: label_player(players[x]), key='live_player_' + mid)
        else:
            st.caption('Usa “Altro” solo per punti o errori non già attribuiti a un fondamentale, per evitare doppioni.')
        st.subheader('Tocca l’esito per registrare l’azione')
        cols = st.columns(2)
        for i, outcome in enumerate(OUTCOMES[skill]):
            if cols[i % 2].button(outcome, key=f'add_{mid}_{skill}_{outcome}', use_container_width=True, type='primary'):
                data['actions'].append({'id': uid(), 'match_id': mid, 'set': int(set_no), 'player_id': pid, 'skill': skill, 'outcome': outcome, 'created': datetime.now().isoformat(timespec='seconds')})
                commit(f'{skill}: {outcome} registrato.')
        actions = [a for a in data['actions'] if a['match_id'] == mid]
        set_actions = [a for a in actions if a['set'] == set_no]
        stats = statistics(set_actions)
        c1, c2, c3 = st.columns(3)
        c1.metric('Azioni nel set', len(set_actions))
        c2.metric('Punti rilevati nel set', stats['Punti rilevati'])
        c3.metric('Errori / murati nel set', stats['Errori / attacchi murati'])
        st.caption('Le azioni non aggiornano il tabellone: inserisci i punteggi nella sezione Partite. La difesa negativa non è automaticamente conteggiata come punto perso.')
        if actions:
            last = actions[-1]
            who = players[last['player_id']]['name'] if last['player_id'] else 'Squadra'
            st.info(f"Ultima azione della partita · set {last['set']} · {who} · {last['skill']} · {last['outcome']}")
            confirm = st.checkbox('Confermo di voler annullare l’ultima azione della partita', key='undo_' + last['id'])
            if st.button('Annulla ultima azione', disabled=not confirm, key='undob_' + last['id']):
                data['actions'] = [a for a in data['actions'] if a['id'] != last['id']]
                commit('Ultima azione annullata.')
        with st.expander('Registro azioni: modifica o elimina'):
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
                    a.update(skill=new_skill, outcome=new_outcome, player_id=new_pid, set=int(new_set))
                    commit('Azione corretta. Le statistiche sono state ricalcolate.')
                confirm = st.checkbox('Confermo di voler eliminare questa azione', key='dela_' + aid)
                if st.button('Elimina azione', disabled=not confirm, key='delab_' + aid):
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
            summary_keys = ['Giocatrice', 'Maglia', 'Ruolo', 'Azioni', 'Punti rilevati', 'Ace', 'Punti attacco', 'Muri punto', 'Ricezione positiva %', 'Efficienza attacco %', 'Errori / attacchi murati']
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
