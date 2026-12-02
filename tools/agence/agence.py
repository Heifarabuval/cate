#!/usr/bin/env python3
"""agence : l'univers d'un projet orchestré sur le canvas Cate.

Seule cette CLI écrit l'état <repo>/.cate/tmp/agence/state.json (verrou fcntl,
écriture atomique). L'humain qui valide s'appelle `agence nom` : AGENCE_NOM, sinon
la clé gitconfig agence.nom, sinon le premier mot de user.name, sinon « L'humain ».

  agence start [--no-notify] [--max-agents N]  canvas « Agence : <repo> » + orchestrateur, puis un seul Interlocuteur (/interlocuteur, spec 010 : écrit des fiches, ne lance rien) relié au panneau agence (idempotent, adopte le vivant), avec --model si modele.interlocuteur est posé ; --no-notify et --max-agents sont ponctuels (spec 008) : valables jusqu'au prochain agence start, jamais écrits dans la politique
  agence boot [--from ID]            par l'orchestrateur : régisseur + page de suivi, reliés
  agence need add|panel|pr|done|drop|list   add --done-when : conditions de fin séparées par une virgule (pr-merged:N, issue-closed:N, ci-green:N, tests-local, report), dérivées de la politique sans elle ; need pr ID N rattache la PR ; add --model <id> --effort <niveau> : réglages voulus, passés par l'orchestrateur à cate agent start ; le suivi montre ceux que cate agent list rend
  agence need log ID "<décision>"    journal daté du besoin ; need show ID le rend, boot rend celui des besoins ouverts
  agence report ID --statut ok|bloque|ecart --sha SHA --pousse oui|non --preuve "<commande + résultat>" [--non-verifie "..."] [--fichiers a,b]  rapport de fin d'un agent (#n34) : le régisseur vérifie le SHA (HEAD du worktree), le push et la propreté du worktree, puis inscrit la ligne au journal du besoin et joue les liens de l'orga (poste suivant, relation verify, panneau rattaché) sans réveiller l'orchestrateur ; écart, blocage ou besoin prêt à clore : un seul message court
  agence draft new|edit|show|sent|drop  brouillons ; seul le bouton Envoyer de la page valide
  agence ask "question" --option "label|effet"... [--merge owner/repo#N]
  agence watch                       régisseur : boucle de suivi + pages (127.0.0.1:<port>)
  agence doctor [--relance]          peut-on relancer Cate sans rien perdre ? oui ou non en première ligne, puis les raisons (lecture seule ; code 0 oui, 1 non)
  agence doctor --prerequis [--hors-cate] [--json] ce qui manque pour orchestrer, une ligne par point avec la commande qui règle (code 1 si un bloquant manque)
  agence guard --mode send|pages     hook PreToolUse (JSON sur stdin) ; --mode obligatoire ; send échoue fermé (ask), pages échoue ouvert
  agence hooks install|uninstall|status [--settings F] [--json]   gardes dans ~/.claude/settings.json (sur commande de l'humain)
  agence declencheurs bilan [--jours N] [--json]  journal des déclencheurs (spec 004) : par commande, décisions, réussites, échecs, gain médian, seuil à réviser ; lecture seule, sans identifiant de panneau ; en lot 2 rien ne part, les décisions sont « blanc »
  agence pratiques show|set|unset|preset [--remplacer]|check|brief [--dev] [--json]  politique de flux du dev (spec 005) : <repo>/.cate/tmp/agence/pratiques.json, puis ~/.config/agence/pratiques.json, puis le preset neutre ; set, unset et preset sont à l'humain
  agence fiche add|edit|etat|note|list|show|brief|plan [--json]  backlog de fiches (spec 010) : <repo>/.cate/tmp/agence/backlog.json ; etat : discussion <-> prête seulement (prête exige titre, type, preuve, priorite, fichiers, vision) ; lancée, faite, abandonnée au clic ; add sans --modele : modele.structurant si la fiche cite une décision structurante, sinon agents.modele, null s'il n'est pas posé ou vaut auto ; brief : texte de la fiche pour l'orchestrateur ; plan F1 F2... : vagues sans fichier commun, chaque attente nommée (dépendance, chevauchement, plafond) ; --remplace F<n>, --doublon-de F<n> (spec 013) : la fiche remplacée ou doublon ne passe plus prête, lien inconnu ou en cycle refusé
  agence decision add|list|show|export [--active] [--json]  registre (spec 010) : decisions.json ; add propose (statut proposée) et pose sa carte Valider, Rejeter ; active, rejetée au clic ; Valider révoque les actives citées par --invalide D<n> ; show liste les fiches qui la citent ; export écrit docs/decisions.md (actives triées par date, spec 013), à commiter par une PR de docs ; Valider une décision structurante pose une carte « Éclairer » pour les fiches qui la citent
  agence lentille F<n> --nom N|--hasard [--carte] [--json]  lentille (spec 010, lot 8) : brief d'angle (consigne de lentilles.json, celui du projet s'il existe, + la fiche seule) ; --carte pose une carte « Éclairer » ; au clic, l'orchestrateur lance un agent à contexte vierge, sa proposition s'attache par agence fiche note, rien n'est tranché
  agence url                         adresse de la page de suivi
  agence nom                         nom de l'humain et sa source
  agence observe list [--jours N] [--refs] [--json]  journal d'observation de l'humain, en lecture seule (spec 003) : par défaut le décompte et les types d'événements, sans adresse ; --refs ajoute une ligne par observation (adresse, identifiant) et avertit que le terminal enregistre la sortie (terminal-logs/, hors rétention de 14 jours et hors « Tout effacer ») ; refusé tant que le réglage cliObservationEnabled est fermé, et jamais lu par un agent

Codes : 0 ok, 1 refus métier, 2 environnement.
"""
import argparse
import contextlib
import fcntl
import glob
import hashlib
import html
import http.client
import http.server
import io
import json
import math
import os
import re
import secrets
import shlex
import shutil
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')  # ceux que cate agent start --effort déclare
JOURS_JOURNAL = 14  # rétention du journal d'observation (RETENTION_DAYS dans src/workspace/observation/contract/retention.ts)
AVERTISSEMENT_REFS = ('agence : attention, un terminal Cate enregistre la sortie de ses commandes (terminal-logs/) : '
                      "les adresses et les identifiants affichés y restent, hors de la rétention de 14 jours et de « Tout effacer ».")
KINDS = ('task', 'cmd', 'pr', 'issue', 'file', 'draft', 'human', 'lentille')  # lentille : besoin jetable né du clic « Éclairer »
CIBLE_RE = re.compile(r'^(slack:[A-Z0-9]+|mail:[^@\s]+@[^@\s]+|issue:[\w.-]+/[\w.-]+'
                      r'|pr:[\w.-]+/[\w.-]+:[\w./-]+:[\w./-]+|comment:[\w.-]+/[\w.-]+#\d+|outil:[\w-]+:[\w.-]+)$')
ORCH_PROMPT = '/orchestrateur'
INTERLOCUTEUR, INTER_PROMPT = 'Interlocuteur', '/interlocuteur'  # spec 010 : un par projet, il écrit des fiches
INTER_DENY = "l'interlocuteur ne lance rien : il écrit des fiches (agence fiche add), l'humain lance au clic."
SETUP, SETUP_PROMPT = 'Setup', '/setup'  # spec 015 : un par projet, il propose des réglages et une orga, l'humain clique
SETUP_DENY = ("l'agent de setup ne passe ni par les besoins, les fiches, les brouillons ni les questions : il propose "
              "(agence pratiques propose, agence org propose) et l'humain valide au clic.")
SONDE = 5  # secondes par appel cate de la sonde dans la garde : un hook ne bloque pas l'agent
CSS = 'https://cdnjs.cloudflare.com/ajax/libs/github-markdown-css/5.5.1/github-markdown.min.css'
PAGES = True  # faux sous --token-stdin : le panneau agence de Cate tient l'interface, plus aucune page ni jeton dans un corps
ICI = os.path.dirname(os.path.realpath(__file__))
CLICS = {'never': 'jamais', 'before': 'avant le travail', 'after': 'après le travail'}
TOKEN = secrets.token_urlsafe(18)  # jeton des formulaires, en mémoire du régisseur seulement


class Refus(Exception):
	code = 1


class Incertain(Refus):
	"""Issue inconnue d'un envoi : le message est peut-être parti, ne jamais renvoyer sans confirmation."""


class Env(Exception):
	code = 2


def _run(cmd, input=None, timeout=120):
	try:
		p = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)
	except (OSError, subprocess.TimeoutExpired) as e:
		return 127, '', str(e)
	return p.returncode, p.stdout, p.stderr


RUN = _run
# ponytail: valeur stockée de owner, lue telle quelle par le panneau (src/panels/agence/contract/suivi.ts) ;
# jamais affichée. Passe à 'humain' avec le panneau (spec 006, L2-05 et L2-15).
OWNER_HUMAIN = 'heifara'


def _propre(v):
	"""Nom d'humain : une ligne, sans caractère de contrôle, espaces réduits, 40 caractères au plus.
	Le gitconfig agence.nom est commun aux worktrees (un agent peut l'écrire) et le nom part dans les notify."""
	return ' '.join(re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', v).split())[:40].strip()


def nom_source():
	"""(nom de l'humain, source), relu à chaque appel : AGENCE_NOM > gitconfig agence.nom > premier mot de user.name > « L'humain ».
	Une valeur vide après nettoyage passe à la source suivante. Par _run, pas RUN : c'est de la configuration,
	pas une commande que les tests simulent."""
	v = _propre(os.environ.get('AGENCE_NOM', ''))
	if v:
		return v, 'AGENCE_NOM'
	for key in ('agence.nom', 'user.name'):
		code, out, _ = _run(['git', 'config', '--get', key], timeout=5)
		v = _propre(out if key == 'agence.nom' else (_propre(out).split() or [''])[0]) if code == 0 else ''
		if v:
			return v, f'git {key}'
	return "L'humain", 'défaut'


def nom():
	return nom_source()[0]


def qui(n):
	"""owner tel que la CLI l'écrit et le lit : « humain » pour la valeur stockée OWNER_HUMAIN."""
	return 'humain' if n['owner'] == OWNER_HUMAIN else n['owner']


def now_iso():
	return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha(text):
	return hashlib.sha256(text.encode()).hexdigest()


# ---------- état ----------

def root():
	r = os.environ.get('AGENCE_ROOT')
	if r:
		return r
	return main_repo(os.getcwd()) or os.getcwd()


def main_repo(path):
	"""Racine du dépôt principal, même depuis un worktree (l'état est partagé par tous les agents)."""
	code, out, _ = RUN(['git', '-C', path, 'rev-parse', '--path-format=absolute', '--git-common-dir'])
	d = out.strip()
	return os.path.dirname(d) if code == 0 and d.startswith('/') and os.path.basename(d) == '.git' else None


def state_file(base=None):
	return os.path.join(base or root(), '.cate', 'tmp', 'agence', 'state.json')


def adir(base=None):
	d = os.path.dirname(state_file(base))
	os.makedirs(os.path.join(d, 'drafts'), exist_ok=True)
	return d


def draft_path(did):
	return os.path.join(adir(), 'drafts', f'{did}.md')


def empty():
	return {'repo': os.path.basename(root()), 'ghRepo': None, 'panels': {}, 'port': None, 'seq': 0,
	        'needs': [], 'drafts': [], 'questions': [], 'notified': [], 'agentsActive': 0, 'agentsWaiting': 0, 'titles': {}, 'ponctuel': {},
	        'orphanVus': {}, 'orphanGardes': [], 'humain': "L'humain", 'garde': None, 'pratiques': None,
	        'backlog': None, 'lot': [], 'rapports': []}  # rapports : `agence report` en attente du régisseur ; backlog : vue publiée pour le panneau agence ; lot : fiches cliquées qui attendent leur place


def politique(agir=False, st=None):
	"""Politique effective (pratiques.py). agir : une commande qui agit selon elle refuse (Env) une politique en erreur.
	st : l'état, dont la couche ponctuelle du dernier `agence start` (spec 008) ; sans lui, l'état sur disque."""
	import pratiques  # à côté de ce fichier (livré par le tarball) ; importé ici : --version et les gardes n'en dépendent pas
	pol = pratiques.charger(root(), os.environ.get('HOME'), (st or load())['ponctuel'])
	if agir and pol['erreur']:
		raise Env(f"pratiques invalides, rien fait : {pol['erreur']} (agence pratiques check)")
	return pol


def valeurs(st):
	"""Valeurs publiées par le dernier tour du régisseur, sinon lues dans les fichiers."""
	return (st.get('pratiques') or politique(st=st))['valeurs']


def publier(pol):
	"""st['pratiques'] : la politique et la vue du formulaire du panneau (spec 008 FR-003), lues dans les mêmes fichiers."""
	import pratiques  # voir politique()
	return {**pol, **pratiques.vue(root(), os.environ.get('HOME'), pol, nom())}


def plafond(st):
	return politique(st=st)['valeurs']['agents.max']  # agents vivants, en plein tour ou en attente ; lu dans la politique, jamais dans un état publié


def load(path=None):
	try:
		with open(path or state_file()) as f:
			st = json.load(f)
	except FileNotFoundError:
		return empty()
	for k, v in empty().items():
		st.setdefault(k, v)
	return st


@contextlib.contextmanager
def tx(base=None):
	"""Lit l'état sous verrou ; l'écrit seulement si le bloc finit sans exception.
	Les effets de apply() (cate, git) sont joués après, verrou libre : un cate lent ne bloque ni clics ni régisseur."""
	with verrou(base):
		st = load(state_file(base))
		yield st
		after = st.pop('_after', [])
		dump(st, base)
	if after:
		run_after(after, base)


@contextlib.contextmanager
def verrou(base=None):
	"""Verrou de l'état : tx() et les écrivains de backlog.json et decisions.json le partagent."""
	with open(os.path.join(adir(base), '.lock'), 'w') as lock:
		fcntl.flock(lock, fcntl.LOCK_EX)
		yield


def dump(st, base=None):
	"""Écrit l'état (atomique). Appelé sous verrou ; tx le fait à la sortie, un clic peut le faire avant un appel externe."""
	fd, tmp = tempfile.mkstemp(dir=adir(base), prefix='tmp-state-')
	with os.fdopen(fd, 'w') as f:
		json.dump({k: v for k, v in st.items() if k != '_after'}, f, ensure_ascii=False, indent=1)
	os.replace(tmp, state_file(base))


def new_id(st, prefix):
	st['seq'] += 1
	return f"{prefix}{st['seq']}"


def find(st, coll, oid):
	for x in st[coll]:
		if x['id'] == oid:
			return x
	raise Refus(f'{oid} introuvable dans {coll}')


def add_need(st, kind, title, ref=None, owner='agent', blocking=False, unblocks=None, source=None,
             panels=(), done_when=None, acceptance=None, model=None, effort=None, issue=None):
	"""Ajoute un besoin ; un besoin ouvert de même (kind, ref) est rendu tel quel (FR-006)."""
	if kind not in KINDS:
		raise Refus(f'kind inconnu : {kind} ({", ".join(KINDS)})')
	ref = None if ref is None else str(ref)
	if ref is not None:
		for n in st['needs']:
			if n['status'] == 'open' and n['kind'] == kind and n['ref'] == ref:
				n['panels'] += [p for p in panels if p not in n['panels']]
				return n, False
	n = {'id': new_id(st, 'n'), 'kind': kind, 'title': title, 'ref': ref, 'owner': owner, 'blocking': blocking,
	     'unblocks': unblocks, 'source': source, 'panels': list(panels), 'doneWhen': done_when,
	     'issue': issue, 'acceptance': acceptance, 'model': model, 'effort': effort, 'evidence': None, 'status': 'open',
	     'closeFailed': False, 'agentBlocked': False,
	     'created': now_iso(), 'createdTs': time.time(), 'updated': now_iso()}
	st['needs'].append(n)
	return n, True


def note(n, text, by):
	"""Ligne datée au journal d'un besoin (by : 'clic' écrit par la CLI sur un clic de l'humain, 'cli' dit par un agent).
	Les états écrits avant ce champ n'en ont pas : toujours lire par n.get('journal', [])."""
	text = ' '.join(text.split())  # une ligne, sans tabulation : un texte d'agent ne forge pas une ligne « clic »
	n.setdefault('journal', []).append({'ts': now_iso(), 'by': by, 'text': text})


def cout_valide(c):
	return isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) and c >= 0


def cout_besoin(n):
	"""Dépense cumulée des panneaux du besoin (dollars), None tant qu'aucun coût n'a été lu."""
	lus = [c for c in (n.get('costByPanel') or {}).values() if c is not None]
	return sum(lus) if lus else None


def cout_projet(st):
	"""(total, partiel) des panneaux de tous les besoins : maximum lu par panneau, un panneau partagé n'étant compté qu'une fois."""
	par_panneau = {}
	for n in st['needs']:
		for p, c in (n.get('costByPanel') or {}).items():
			if c is not None or p not in par_panneau:
				par_panneau[p] = c if c is None else max(c, par_panneau.get(p) or 0)
	lus = [c for c in par_panneau.values() if c is not None]
	return (sum(lus) if lus else None), len(lus) < len(par_panneau)


def cout_texte(total, partiel):
	return ('au moins ' if partiel else '') + dollars(total)


def dollars(c):
	return f'{c:.2f}'.replace('.', ',') + ' $'


def need_text(n):
	"""Besoin et son journal, une ligne chacun."""
	head = f"{n['id']}\t{n['status']}\t{n['kind']}\t{qui(n)}\t{n['title']}"
	orig = n.get('origines') or {}  # besoin ou workspace (spec 008) ; absent d'un besoin ancien
	voulu = ' '.join(f'--{k} {n[k]}' + (f' ({orig[k]})' if k in orig else '') for k in ('model', 'effort') if n.get(k))
	return '\n'.join([head] + ([f'\tréglages : {voulu}'] if voulu else []) + [f"\t{j['ts']}\t{j['by']}\t{j['text']}" for j in n.get('journal', [])])


def close_need(st, nid, status, evidence=None):
	n = find(st, 'needs', nid)
	if n['status'] != 'open':
		raise Refus(f"{nid} est déjà {n['status']}")
	if status == 'done' and not (evidence or n['evidence']):
		raise Refus('preuve requise pour passer en fait : --evidence (sortie de test, lien, SHA)')
	n.update(status=status, evidence=evidence or n['evidence'], updated=now_iso())
	return n


def fin_lisible(n):
	"""doneWhen dans la grammaire (FR-009) ; un texte libre écrit avant elle se lit « aucune condition », sans migration."""
	import pratiques  # voir politique()
	try:
		return bool(n['doneWhen']) and bool(pratiques.conditions(n['doneWhen']))
	except pratiques.Invalide:
		return False


def preuves_nommees(n):
	"""Noms des preuve:NOM de la condition de fin (spec 012)."""
	import pratiques  # voir politique()
	return [arg for nom, arg in pratiques.conditions(n['doneWhen']) if nom == 'preuve'] if fin_lisible(n) else []


def done_preuves(nid, evidence):
	"""need done d'une tâche de métier (spec 012, FR-008) : --evidence contrôlée pour une preuve fichier ou lien (journal :
	chemin et SHA-256, ou lien) ; une preuve clic pose la carte de preuve, seul le clic de l'humain la ferme.
	Rend la preuve de fermeture quand tout est reçu ; Refus sinon."""
	import metiers
	import pratiques  # voir politique()
	types = pratiques.preuves_du_metier(politique(agir=True)['valeurs'])
	n = find(load(), 'needs', nid)
	noms = preuves_nommees(n)
	inconnues = [x for x in noms if x not in types]
	if inconnues:
		raise Refus(f"{nid} : preuve {', '.join(inconnues)} inconnue du métier actif (preuves : {', '.join(types) or 'aucune'})")
	recues = dict(n.get('preuves') or {})
	a_saisir = [x for x in noms if x not in recues and types[x] != 'clic']
	clics = [x for x in noms if x not in recues and types[x] == 'clic']
	if evidence:
		if not a_saisir:
			raise Refus(f"{nid} : preuve {', '.join(clics)} (clic) : --evidence refusé, seul le clic de {nom()} sur la carte de preuve la ferme")
		x = a_saisir.pop(0)  # ponytail: une --evidence pour la première preuve à saisir ; deux preuves fichier : deux appels
		try:
			texte = metiers.verifier_preuve(types[x], evidence, root())
		except metiers.Invalide as err:
			raise Refus(f'{nid} : preuve {x} ({types[x]}) refusée : {err}')
		with tx() as st:
			m = find(st, 'needs', nid)
			m.setdefault('preuves', {})[x] = texte
			note(m, f'preuve {x} : {texte}', 'cli')
		recues[x] = texte
	if a_saisir:
		raise Refus(f"{nid} pas encore fait : " + ', '.join(f'preuve attendue : {x} ({types[x]})' for x in a_saisir))
	if clics:
		with tx() as st:
			qids = [carte_preuve(st, find(st, 'needs', nid), x) for x in clics]
		raise Refus(f"{nid} pas encore fait : preuve {', '.join(clics)} attendue : carte de preuve {', '.join(qids)}, "
		            f"la tâche se ferme sur le clic « Validé » de {nom()}")
	return '; '.join(f'{k} : {v}' for k, v in recues.items())


def carte_preuve(st, n, x):
	"""Carte de preuve clic (spec 012) : « Validé » ou « Pas encore » ; une seule ouverte par besoin et preuve."""
	import metiers
	base = f"/besoin/{n['id']}/preuve/{x}/"
	for q in st['questions']:
		if q['answer'] is None and base + 'valide' in (q.get('clics') or []):
			return q['id']
	m = metiers.metier(metiers.charger(), politique()['valeurs']['metier'])
	explique = next((p['explique'] for p in m['validateur'] if p['nom'] == x), '') if m else ''
	return poser_carte(st, f"Preuve « {x} » de « {n['title']} » : {explique}",
	                   [{'label': 'Validé', 'detail': 'la tâche passe en fait'},
	                    {'label': 'Pas encore', 'detail': 'la tâche reste ouverte'}], [base + 'valide', base + 'attendre'])


def click_preuve(path):
	"""Clic sur une carte de preuve ouverte : « Validé » note la preuve et ferme la tâche quand tout est reçu ;
	« Pas encore » la laisse ouverte, journal « <preuve> attendu ». Sans carte ouverte qui propose ce clic : 409."""
	_, _, nid, _, x, choix = path.split('/')
	with tx() as st:
		q = next((q for q in st['questions'] if q['answer'] is None and path in (q.get('clics') or [])), None)
		if q is None:
			return 409, 'Aucune carte de preuve ouverte ne propose ce clic.'
		n = find(st, 'needs', nid)
		label = q['options'][q['clics'].index(path)]['label']
		fermer_carte(st, q, label)
		if choix == 'attendre':
			note(n, f'{x} attendu : {nom()} a répondu « {label} »', 'clic')
			return 303, '/'
		n.setdefault('preuves', {})[x] = f'clic de {nom()} « {label} »'
		note(n, f'preuve {x} : clic de {nom()} « {label} »', 'clic')
		if n['status'] == 'open' and all(k in n['preuves'] for k in preuves_nommees(n)):
			close_need(st, nid, 'done', '; '.join(f'{k} : {v}' for k, v in n['preuves'].items()))
			apply(st, [('close', p, nid) for p in n['panels']])
			notify(st['panels'].get('orchestrator'), f"{nom()} a validé la preuve {x} : {n['title']} ({nid}) est fait.")
	return 303, '/'


def nums_fin(n):
	"""Numéros GitHub que la condition de fin du besoin lit."""
	import pratiques  # voir politique()
	return {arg for _, arg in pratiques.conditions(n['doneWhen']) if (arg or '').isdigit()} if fin_lisible(n) else set()


def fin(n, gh, evidence=None):
	"""(fait, manques) de la condition de fin ; (False, []) sans condition lisible."""
	import pratiques  # voir politique()
	return pratiques.evaluer(n['doneWhen'], gh, evidence) if fin_lisible(n) else (False, [])


def manques_machine(st, nid, evidence):
	"""need done : ce qui manque encore, lu sur GitHub maintenant ; les conditions humaines valent par --evidence."""
	n = find(st, 'needs', nid)
	if n['status'] != 'open' or not fin_lisible(n):
		return []
	return fin(n, gh_states(st, sorted(nums_fin(n), key=int)), evidence)[1]


# ---------- cate et gh ----------

def require_cate():
	if not os.environ.get('CATE_SOCKET'):
		raise Env('à lancer depuis un terminal Cate (CATE_SOCKET absent)')


def cate(*args, timeout=120):
	code, out, err = RUN(['cate', *map(str, args), '--json'], timeout=timeout)
	if code != 0:
		raise Refus(f"cate {' '.join(map(str, args[:2]))} : {(err or out).strip()}")
	out = out.strip()
	try:
		return json.loads(out) if out else {}
	except ValueError:  # sortie non JSON : un refus comme les autres, que le tour du régisseur attrape
		raise Refus(f"cate {' '.join(map(str, args[:2]))} : sortie illisible")


def live_rows(timeout=120):
	"""Panneaux vivants par id ; None si la réponse est illisible (le régisseur saute alors son tour)."""
	rows = cate('panel', 'list', timeout=timeout)
	if not isinstance(rows, list) or not all(isinstance(r, dict) and 'panelId' in r for r in rows):
		return None
	return {r['panelId']: r for r in rows}


def sous_panneau_agence(st):
	"""Vrai si l'orchestrateur du projet est un panneau agence : il affiche lui-même brouillons et questions (q20)."""
	rows = live_rows()  # ponytail: un cate panel list par draft ou ask ; cache dans le régisseur si on en crée des dizaines par minute
	return bool(rows) and (rows.get(st['panels'].get('orchestrator')) or {}).get('type') == 'agence'


def caller_panel(timeout=120):
	"""Panneau du terminal qui appelle la CLI : cate ne le donne pas, on le trouve en le renommant une seconde, puis on rétablit."""
	with contextlib.suppress(Refus):
		rows = live_rows(timeout) or {}
		pid = (cate('panel', 'title', f'agence-{secrets.token_hex(4)}', timeout=timeout) or {}).get('panelId')
		if pid in rows:
			title(pid, rows[pid].get('title') or '')
		return pid if pid in rows else None


def refuse_interlocuteur():
	"""Seconde barrière de FR-002 (spec 010), sans hook : refus si l'appelant est l'interlocuteur enregistré.
	Sonde seulement s'il en existe un ; sonde en échec : rien ne prouve que c'est lui, on laisse passer."""
	inter = load()['panels'].get('interlocuteur')
	if inter and caller_panel() == inter:
		raise Refus(INTER_DENY)


def refuse_setup():
	"""FR-009 (spec 015), même seconde barrière que refuse_interlocuteur : refus si l'appelant est l'agent de setup enregistré."""
	setup = load()['panels'].get('setup')
	if setup and caller_panel() == setup:
		raise Refus(SETUP_DENY)


def caller_is_orchestrator():
	me = caller_panel()  # None (sonde en échec) ou orchestrateur absent ne prouvent rien
	return me is not None and me == load()['panels'].get('orchestrator')


def launch(n, panels):
	"""Panneaux enregistrés comme lancés pour ce besoin par l'orchestrateur : les seuls qu'on force à la fermeture."""
	n['launched'] = n.get('launched', []) + [p for p in panels if p in n['panels'] and p not in n.get('launched', [])]


def title(panel, text):
	with contextlib.suppress(Refus):
		cate('panel', 'title', '--panel', panel, text)


def link(frm, to, kind='context', label=None):
	if not frm or not to:
		return
	args = ['panel', 'link', frm, to, '--kind', kind] + (['--label', label] if label else [])
	try:
		cate(*args)
	except Refus as e:
		log(f'lien {frm} -> {to} refusé : {e}')


def notify(panel, msg):
	if not panel:
		return
	try:
		cate('agent', 'send', '--panel', panel, msg)
	except Refus as e:
		log(f'message à {panel} non remis : {e}')


TOAST = ['osascript', '-e', 'on run argv', '-e', 'display notification (item 2 of argv) with title (item 1 of argv)',
         '-e', 'end run', '--']  # script constant : titre et texte passent en arguments, jamais dans le script


def toast(titre, texte):
	"""Notification système macOS, sans dépendance. La CLI cate n'en offre pas. Un échec est loggé, jamais levé.
	Limite : osascript ne sait pas attacher d'action au clic (il ouvre l'éditeur de scripts), donc rien n'ouvre la ligne."""
	titre, texte = ' '.join(titre.split())[:60], ' '.join(texte.split())[:200]  # titres et besoins viennent d'agents
	code, _, err = RUN([*TOAST, titre, texte], timeout=5)
	if code != 0:
		log(f'notification non envoyée : {err.strip()}')


def bloque_sur_saisie(a):
	"""Agent arrêté sur une permission ou une question : il attend une saisie ET ne peut pas recevoir de prompt.
	Sinon (waitingForInput, prompt libre) son tour est fini : au repos, rien à répondre (#196). Seul endroit qui le dit."""
	return a.get('state') == 'waitingForInput' and not a.get('canReceivePrompt', True)


def attend(n):
	"""Ligne ouverte qui attend l'humain : liste « À toi » du suivi (le bloquant d'abord)."""
	return n['status'] == 'open' and (n['owner'] == OWNER_HUMAIN or n['blocking'] or n['agentBlocked'] or n['closeFailed'])


def action_attendue(st, n):
	perm = n.get('perm') or {}
	if perm.get('choix'):
		return f"Oui ou Non : {perm['commande']}"
	if n['agentBlocked']:
		return f"à traiter dans le panneau {st['titles'].get(n.get('blockedPanel')) or ''}".strip() + (f" : {perm['commande']}" if perm.get('commande') else '')
	if n.get('worktree'):
		return 'garder ou supprimer le worktree'
	if n.get('orphan'):
		return 'fermer ou garder le panneau'
	if n['kind'] == 'draft':
		return 'lire et envoyer le brouillon'
	if n['kind'] == 'human' and (n['ref'] or '').startswith('q'):
		return 'répondre'
	return 'fermeture refusée' if n['closeFailed'] else 'à faire'


def log(msg):
	print(f"{time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)


def url(st, path):
	return f"http://127.0.0.1:{st['port']}{path}"


def gh_repo(st):
	"""Dépôt du projet, relu du remote origin à chaque appel : `gh repo view` préfère `upstream` dans un fork,
	et l'ancien ghRepo de l'état ne sert que de repli quand origin est illisible, puis gh repo view."""
	try:
		st['ghRepo'] = repo_origin(root())
	except ValueError:
		if not st.get('ghRepo'):
			code, out, _ = RUN(['gh', 'repo', 'view', '--json', 'nameWithOwner', '-q', '.nameWithOwner'])
			st['ghRepo'] = out.strip() if code == 0 and out.strip() else None
	return st['ghRepo']


def free_port():
	with socket.socket() as s:
		s.bind(('127.0.0.1', 0))
		return s.getsockname()[1]


# ---------- démarrage ----------

def entier_positif(v):
	if not v.isdigit() or int(v) < 1:
		raise argparse.ArgumentTypeError(f'entier >= 1 attendu, reçu {v!r}')
	return int(v)


def jours_valides(v):
	if not (v.isascii() and v.isdigit()) or int(v) > JOURS_JOURNAL:
		raise argparse.ArgumentTypeError(f'entier de 0 à {JOURS_JOURNAL} attendu, reçu {v!r}')
	return int(v)


def cmd_start(a):
	"""Les options sont ponctuelles (spec 008 FR-009) : la couche est remplacée par les seules options passées, jamais
	écrite dans la politique ; refusée comme un réglage (bornes et cohérences, phrase du schéma)."""
	require_cate()
	import pratiques  # voir politique()
	ponctuel = {k: v for k, v in (('agents.max', a.max_agents),
	                              ('notifications.systeme', None if a.notify is None else 'oui' if a.notify else 'non'))
	            if v is not None}
	try:
		pratiques.verifier(root(), os.environ.get('HOME'), ponctuel)
	except pratiques.Invalide as err:
		raise Env(f'pratiques : {err} ({err.phrase})')
	live = live_rows()
	if live is None:
		raise Refus('cate panel list illisible')
	with tx() as st:
		st['ponctuel'] = ponctuel
		st['pratiques'] = publier(politique(st=st))
		p = st['panels']
		orch = p.get('orchestrator')
		if orch not in live:
			try:  # Cate avec le type de panneau agence : un seul panneau remplace canvas, orchestrateur, régisseur et suivi
				p['orchestrator'] = cate('panel', 'create', 'agence')['panelId']
			except Refus as err:
				if 'agence' not in str(err):  # autre refus : on ne le masque pas
					raise
			else:
				title(p['orchestrator'], f"Agence : {st['repo']}")
				print(f"panneau agence {p['orchestrator']}{equipe(live, p)}")
				return 0
		elif live[orch].get('type') == 'agence':
			print(f'panneau agence {orch}{equipe(live, p)}')
			return 0
		if p.get('canvas') not in live:
			titre = f"Agence : {st['repo']}"
			p['canvas'] = adopt(live, titre, 'canvas') or cate('panel', 'create', 'canvas')['panelId']
			title(p['canvas'], titre)
	with tx() as st:  # le canvas est enregistré avant l'orchestrateur : un démarrage en échec se relance sans doublon
		p = st['panels']
		if p.get('orchestrator') not in live:
			r = cate('agent', 'start', '--canvas', p['canvas'], '--agent', 'claude-code', '--title', 'Orchestrateur',
			         ORCH_PROMPT)
			p['orchestrator'] = r['panelId']
		print(f"canvas {p['canvas']}, orchestrateur {p['orchestrator']}{equipe(live, p, p['canvas'])}")
	return 0


def interlocuteur(live, p, canvas=None):
	"""Un seul interlocuteur par projet (spec 010, FR-001) : l'enregistré vivant, sinon le vivant de son titre, sinon un neuf ;
	enregistré dès sa création, relié au panneau agence (ou à l'orchestrateur sur un canvas)."""
	if p.get('interlocuteur') in live:
		return p['interlocuteur']
	p['interlocuteur'] = adopt(live, INTERLOCUTEUR, 'terminal')
	if not p['interlocuteur']:
		modele = politique()['valeurs']['modele.interlocuteur']  # posé par l'humain seul (spec 010, FR-010) ; null : défaut du CLI
		p['interlocuteur'] = cate('agent', 'start', *(['--canvas', canvas] if canvas else []), '--agent', 'claude-code',
		                          '--title', INTERLOCUTEUR, *(['--model', modele] if modele else []), INTER_PROMPT)['panelId']
	link(p['interlocuteur'], p['orchestrator'], 'context', 'Fiches')
	return p['interlocuteur']


SETTINGS_HINT = ("réglages CLI du workspace à activer dans Cate : panneaux (cliPanelReadEnabled, cliPanelControlEnabled), "
                 "agents (cliAgentReadEnabled, cliAgentControlEnabled), terminaux (cliTerminalReadEnabled, cliTerminalInputEnabled)")


def adopt(live, title_, kind):
	"""Panneau vivant de ce titre et de ce type, laissé par un boot interrompu."""
	return next((p for p, r in live.items() if r.get('title') == title_ and r.get('type', kind) == kind), None)


def poste_interlocuteur():
	"""L'orga du workspace déclare-t-elle le poste `interlocuteur` ? Sans fichier (solo) ou fichier invalide : non, rien ne s'ouvre."""
	try:
		r = org_lire()
	except Env:
		return False
	return bool(r.get('ok')) and 'interlocuteur' in r['org']['roles']


def equipe(live, p, canvas=None):
	"""Ouvre l'interlocuteur si l'orga a ce poste (start et boot) ; rend le texte à ajouter à la sortie."""
	if not poste_interlocuteur():
		return ', pas de poste interlocuteur'
	return f', interlocuteur {interlocuteur(live, p, canvas)}'


def cmd_boot(a):
	"""Chaque panneau est enregistré dès sa création : un boot interrompu se reprend sans doublon."""
	require_cate()
	live = live_rows()
	if live is None:
		raise Refus('cate panel list illisible')
	me = caller_panel() if a.frm else None
	if me is not None and me != a.frm:
		raise Refus(f"--from {a.frm} n'est pas le panneau qui appelle ({me}) : l'orchestrateur se déclare depuis son propre panneau")
	with tx() as st:
		p = st['panels']
		if a.frm:
			if p.get('orchestrator') not in (None, a.frm) and p['orchestrator'] in live:
				raise Refus(f"un orchestrateur vivant est déjà enregistré ({p['orchestrator']}) : --from {a.frm} refusé")
			p['orchestrator'] = a.frm
		orch = p.get('orchestrator')
		for n in st['needs']:  # reprise après /clear : ce qui a été décidé
			if n['status'] == 'open':
				print(need_text(n))
		if not st['port']:
			st['port'] = free_port()
		if orch in live and live[orch].get('type') == 'agence':  # le panneau tient lui-même régisseur et suivi
			# Un clic sur « Start Agence » suffit : la boîte de validation vient avec, et l'interlocuteur si l'orga a ce poste.
			if not any(r.get('type') == 'boite' for r in live.values()):
				cate('panel', 'create', 'boite')
			print('régisseur tenu par le panneau agence' + equipe(live, p))
			return 0
		reg = p.get('regisseur') if p.get('regisseur') in live else adopt(live, 'Régisseur', 'terminal')
		fresh = reg is None
		if fresh:
			reg = cate('panel', 'create', 'terminal')['panelId']
			title(reg, 'Régisseur')
			link(orch, reg, 'context', 'Tient le suivi')
		p['regisseur'] = reg
		port = st['port']
	if fresh or not regisseur_up(port):
		try:
			cate('terminal', 'type', '--panel', reg, f"cd {shq(root())} && agence watch")
			cate('terminal', 'press', '--panel', reg, 'Enter')
		except Refus as err:
			if 'terminal-input-disabled' in str(err):
				raise Refus(f'Cate refuse la saisie dans le terminal du régisseur ; {SETTINGS_HINT}. Puis relance « agence boot ».')
			raise
	with tx() as st:
		p = st['panels']
		if p.get('suivi') not in live:
			b = adopt(live, 'Suivi', 'browser') or cate('panel', 'create', 'browser', url(st, '/'))['panelId']
			title(b, 'Suivi')
			p['suivi'] = b
			link(p.get('orchestrator'), b, 'context', 'Suivi')
		print(url(st, '/'))
	return 0


def regisseur_up(port):
	with socket.socket() as s:
		s.settimeout(0.3)
		return s.connect_ex(('127.0.0.1', port)) == 0


def shq(s):
	return "'" + s.replace("'", "'\\''") + "'"


# ---------- besoins ----------

def cmd_need(a):
	if a.action == 'add':
		if (a.ref or '').strip().lower().startswith('fiche:'):  # seul le clic « Lancer » crée le besoin d'une fiche, en toute casse
			raise Refus('la référence fiche: est réservée au clic « Lancer » : agence fiche, puis le clic de l\'humain.')
		if a.kind == 'human':  # sans carte, la ligne « À faire » n'a ni bouton ni réponse possible (issue 207)
			raise Refus(f"un besoin human naît d'une carte : agence ask --option ... \"<question>\" ({nom()} répond d'un clic)")
		panels = load()['panels']
		me = caller_panel() if a.panel or panels.get('interlocuteur') or panels.get('setup') else None  # une seule sonde pour les usages
		if me is not None and me == panels.get('interlocuteur'):
			raise Refus(INTER_DENY)
		if me is not None and me == panels.get('setup'):
			raise Refus(SETUP_DENY)
		import pratiques  # voir politique()
		done_when = a.done_when
		if done_when is not None:
			try:
				pratiques.conditions(done_when, saisie=True, preuves=pratiques.preuves_du_metier(politique(agir=True)['valeurs'])
				                     if 'preuve:' in done_when else None)
			except pratiques.Invalide as err:
				raise Env(str(err))
		origines = {k: 'besoin' for k in ('model', 'effort') if getattr(a, k)}
		if a.kind == 'task':
			v = politique(agir=True)['valeurs']
			if v['issue'] == 'obligatoire' and not a.issue:
				raise Refus('issue obligatoire (pratiques) : une tâche porte --issue N')
			done_when = done_when or pratiques.done_when_defaut(v)
			for k, cle in (('model', 'agents.modele'), ('effort', 'agents.effort')):  # spec 008 FR-012 : l'option l'emporte
				if not getattr(a, k) and v[cle] != 'auto':
					setattr(a, k, v[cle])
					origines[k] = 'workspace'
		by_orch = bool(a.panel) and me is not None and me == panels.get('orchestrator')
		with tx() as st:
			owner = OWNER_HUMAIN if a.owner == 'humain' else a.owner
			n, _ = add_need(st, a.kind, a.title, ref=a.ref, owner=owner, blocking=a.blocking, unblocks=a.unblocks,
			                source=a.frm, panels=a.panel or (), done_when=done_when, acceptance=a.acceptance,
			                model=a.model, effort=a.effort, issue=a.issue)
			n.setdefault('origines', origines)  # besoin rendu tel quel (doublon) : ses origines restent
			if by_orch:
				launch(n, a.panel)
		print(n['id'])
	elif a.action == 'panel':
		by_orch = caller_is_orchestrator()
		with tx() as st:
			n = find(st, 'needs', a.id)
			if a.panel_id not in n['panels']:
				n['panels'].append(a.panel_id)
			if by_orch:
				launch(n, [a.panel_id])
	elif a.action == 'pr':
		import pratiques  # voir politique()
		with tx() as st:
			n = find(st, 'needs', a.id)
			dw = fin_lisible(n) and pratiques.rattacher(n['doneWhen'], a.num)
			if not dw:
				raise Refus(f"{a.id} n'a pas de condition de PR à rattacher (doneWhen : {n['doneWhen']})")
			n['doneWhen'] = dw
	elif a.action in ('done', 'drop'):
		if a.action == 'done' and preuves_nommees(find(load(), 'needs', a.id)):
			a.evidence = done_preuves(a.id, a.evidence)  # spec 012 : Refus tant qu'une preuve manque
		elif a.action == 'done':
			manques = manques_machine(load(), a.id, a.evidence)
			if manques:
				raise Refus(f"{a.id} pas encore fait : {', '.join(manques)}")
		me = caller_panel() if a.close else None  # jamais fermé par son propre appel, ni plus tard par le régisseur
		with tx() as st:
			n = close_need(st, a.id, 'done' if a.action == 'done' else 'dropped', a.evidence)
			n['closeSkip'] = me
			apply(st, [('close', p, n['id']) for p in n['panels'] if p != me] if a.close else [])
	elif a.action == 'jeter':  # spec 013 lot 7 : une carte, rien fermé ni retiré sans le clic de l'humain
		with tx() as st:
			n = find(st, 'needs', a.id)
			if n['status'] != 'open':
				raise Refus(f"{a.id} est {n['status']} : plus rien à jeter")
			carte_jeter(st, n)
	elif a.action == 'log':
		if not a.text.strip():
			raise Refus('décision vide')
		with tx() as st:
			note(find(st, 'needs', a.id), a.text.strip(), 'cli')
	elif a.action == 'show':
		print(need_text(find(load(), 'needs', a.id)))
	else:
		st = load()
		for n in st['needs']:
			if a.open and n['status'] != 'open':
				continue
			print(need_text(n).split('\n')[0])
	return 0


# ---------- fiches et décisions (spec 010) ----------

@contextlib.contextmanager
def registres():
	"""Backlog et registre validés, sous le verrou de l'état ; chacun réécrit à la sortie s'il a changé.
	Un fichier invalide (édité à la main) : Env, rien écrit."""
	import backlog  # à côté de ce fichier (livré par le tarball) ; importé ici : --version et les gardes n'en dépendent pas
	racine = root()
	with verrou():
		try:
			r = backlog.charger(racine)
		except backlog.Invalide as err:
			raise Env(f'{err} ; rien écrit, corriger le fichier à la main')
		avant = {k: json.dumps(v) for k, v in r.items()}
		try:
			yield r
		except backlog.Refus as err:
			raise Refus(str(err))
		for k, v in r.items():
			if json.dumps(v) != avant[k]:
				backlog.ecrire(racine, f'{k}.json', v)


def fiche_texte(f, long=False):
	ligne = f"{f['id']}  {f['etat']:<10} {f['priorite'] or '-':<3} {f['type'] or '-':<7} {f['titre']}"
	if not long:
		return ligne
	champs = [(c, ', '.join(f[c]) if isinstance(f[c], list) else f[c]) for c in
	          ('preuve', 'fichiers', 'dependances', 'remplace', 'doublonDe', 'vision', 'modele', 'decisions', 'besoin',
	           'creee', 'maj')]
	return '\n'.join([ligne] + [f'  {c} : {v}' for c, v in champs if v not in (None, '')] +
	                 [f"  {j['ts']} {j['by']} : {j['text']}" for j in f['journal']])


def decision_texte(x, long=False):
	ligne = f"{x['id']}  {x['statut']:<9} {'structurante ' if x['structurante'] else ''}{x['objet']}"
	if not long:
		return ligne
	return '\n'.join([ligne, f"  pourquoi : {x['pourquoi']}", f"  date : {x['date']}"] +
	                 [f'  {c} : {", ".join(x[c])}' for c in ('alternatives', 'invalide', 'fiches') if x.get(c)] +
	                 ([f"  révoquée par : {x['revoqueePar']}"] if x['revoqueePar'] else []))


def sortie(objet, json_, texte):
	print(json.dumps(objet, ensure_ascii=False, indent=1) if json_ else texte)


def cmd_fiche(a):
	"""Fiches du backlog : add, edit, etat et note écrivent ; list et show lisent. Lancée, faite, abandonnée : au clic."""
	import backlog  # voir registres()
	if a.action in ('add', 'edit', 'etat', 'note'):
		refuse_setup()
	champs = {'titre': getattr(a, 'titre_opt', None), 'type': a.type, 'preuve': a.preuve, 'priorite': a.priorite,
	          'fichiers': a.fichier, 'dependances': a.dependance, 'remplace': a.remplace, 'doublonDe': a.doublon_de, 'vision': a.vision,
	          'modele': a.modele, 'decisions': a.decision} if a.action in ('add', 'edit') else {}
	champs = {k: v for k, v in champs.items() if v is not None}
	propose = a.action == 'add' and 'modele' not in champs and politique(agir=True)['valeurs']  # spec 010, lot 7
	with registres() as r:
		b = r['backlog']
		if a.action == 'add':
			if propose:
				champs['modele'] = backlog.modele_propose(propose, champs.get('decisions', []), r['decisions']['decisions'])
			f = backlog.ajouter(b, a.titre, now_iso(), **champs)
		elif a.action == 'edit':
			if a.retire_dependance:  # liste complète moins les retraits ; --dependance ajoute à ce qui reste
				reste = [d for d in backlog.trouver(b['fiches'], a.id)['dependances'] if d not in a.retire_dependance]
				champs['dependances'] = reste + [d for d in champs.get('dependances', []) if d not in reste]
			f = backlog.modifier(b, a.id, now_iso(), **champs)
		elif a.action == 'etat':
			f = backlog.transition(b, a.id, a.etat, now_iso())
		elif a.action == 'note':
			f = backlog.noter(b, a.id, a.texte, now_iso())
		elif a.action == 'show':
			f = backlog.trouver(b['fiches'], a.id)
			return sortie(f, a.json, fiche_texte(f, long=True))
		elif a.action == 'brief':
			texte = backlog.brief(backlog.trouver(b['fiches'], a.id), r['decisions']['decisions'],
			                      politique()['valeurs']['plan.validation'], connecteurs_en_ecriture(politique()['valeurs']))
			return sortie(texte, a.json, texte)
		elif a.action == 'plan':
			p = plan_lancement(load(), b['fiches'], [backlog.trouver(b['fiches'], i) for i in a.ids])
			return sortie(p, a.json, '\n'.join([f"vague {i + 1} : {', '.join(v)}" for i, v in enumerate(p['vagues'])] +
			                                   [f'part : {", ".join(p["part"]) or "aucune"}'] +
			                                   [f'{i} attend : {m}' for i, m in p['attente'].items()]))
		else:
			fiches = [f for f in b['fiches'] if not a.etat or f['etat'] == a.etat]
			return sortie(fiches, a.json, '\n'.join(fiche_texte(f) for f in fiches)) if fiches or a.json else 0
	sortie(f, a.json, f['id'])


def connecteurs_en_ecriture(v):
	"""« Nom (id) » des connecteurs ouverts en écriture par la politique (spec 012), pour le brief d'une fiche (013 T072)."""
	import metiers
	try:
		cat = metiers.charger()
	except metiers.Invalide:
		return list(v['connecteurs.ecriture'])
	return [f"{(metiers.connecteur(cat, i) or {'nom': i})['nom']} ({i})" for i in v['connecteurs.ecriture']]


def cmd_decision(a):
	"""Registre : add écrit une décision proposée et sa carte ; list et show lisent. Active, rejetée, révoquée : au clic."""
	import backlog  # voir registres()
	if a.action == 'add':
		with tx() as st:  # décision et carte sous le même verrou ; l'état d'abord, comme ecrire_backlog
			r, erreur = registres_sous_verrou()
			if erreur:
				raise Env(f'{erreur} ; rien écrit, corriger le fichier à la main')
			try:
				x = backlog.decision_ajouter(r['decisions'], a.objet, a.pourquoi, now_iso(), a.alternative or (), a.invalide or (),
				                             a.structurante)
			except backlog.Refus as err:
				raise Refus(str(err))
			carte_decision(st, r['decisions'], x)
			dump(st)
			backlog.ecrire(root(), 'decisions.json', r['decisions'])
		return sortie(x, a.json, x['id'])
	with registres() as r:
		d = r['decisions']
		if a.action == 'export':  # registre durable (spec 013, Q1) : un fichier du dépôt, commité par une PR de docs
			code, top, _ = RUN(['git', 'rev-parse', '--show-toplevel'])  # le dépôt courant, worktree compris
			cible = os.path.abspath(a.out) if a.out else os.path.join(top.strip() if code == 0 else root(), 'docs', 'decisions.md')
			os.makedirs(os.path.dirname(cible), exist_ok=True)
			fd, tmp = tempfile.mkstemp(dir=os.path.dirname(cible), prefix='.tmp-decisions-')
			try:
				with os.fdopen(fd, 'w') as f:
					f.write(backlog.registre_md(d))
				os.chmod(tmp, 0o644)
				os.replace(tmp, cible)
			except BaseException:
				os.unlink(tmp)
				raise
			return print(cible)
		if a.action == 'show':  # fiches qui la citent : lien inverse calculé, jamais stocké (spec 013, FR-004)
			x = backlog.trouver(d['decisions'], a.id)
			x = {**x, 'fiches': [f['id'] for f in r['backlog']['fiches'] if x['id'] in f['decisions']]}
			return sortie(x, a.json, decision_texte(x, long=True))
		xs = backlog.decisions_actives(d) if a.active else d['decisions']
		return sortie(xs, a.json, '\n'.join(decision_texte(x) for x in xs)) if xs or a.json else 0


def cmd_lentille(a):
	"""Brief d'une lentille (lecture seule), ou --carte : une carte « Éclairer » ; aucun agent lancé ici."""
	import backlog  # voir registres()
	if a.carte:
		with tx() as st:
			if not st['port']:
				raise Refus("régisseur non démarré : l'orchestrateur lance d'abord « agence boot »")
			r, erreur = registres_sous_verrou()
			if erreur:
				raise Env(f'{erreur} ; rien écrit, corriger le fichier à la main')
			try:
				f = backlog.trouver(r['backlog']['fiches'], a.id)
			except backlog.Refus as err:
				raise Refus(str(err))
			if f['etat'] in backlog.TERMINAUX:
				raise Refus(f"{a.id} est {f['etat']}")
			carte_eclairer(st, [f], f'{a.id} à la demande', demande=True)
		return 0
	try:
		x = backlog.tirer(backlog.charger_lentilles(backlog.fichier_lentilles(root())), a.nom)
	except backlog.Invalide as err:
		raise Env(str(err))
	except backlog.Refus as err:
		raise Refus(str(err))
	with registres() as r:
		texte = backlog.brief_lentille(backlog.trouver(r['backlog']['fiches'], a.id), x)
	return sortie({'nom': x['nom'], 'modele': x['modele'], 'brief': texte}, a.json, texte)


# ---------- brouillons ----------

def cmd_draft(a):
	if a.action == 'new':
		require_cate()
		refuse_interlocuteur()
		refuse_setup()
		if not CIBLE_RE.match(a.cible or ''):
			raise Refus('cible invalide : slack:<canal>, mail:<adresse>, issue:<owner/repo>, '
			            'pr:<owner/repo>:<base>:<head>, comment:<owner/repo>#<N>, outil:<connecteur>:<outil>')
		texte = sys.stdin.read() if a.texte == '-' else a.texte
		if a.cible.startswith('outil:'):
			texte = carte_outil(a.cible, texte)
		if a.cible.startswith('pr:'):
			branche_de_pr(a.cible)  # avant la carte : l'humain ne reçoit pas un brouillon qui ne peut pas partir
		with tx() as st:
			if not st['port']:
				raise Refus("régisseur non démarré : l'orchestrateur lance d'abord « agence boot »")
			did = new_id(st, 'd')
			with open(draft_path(did), 'w') as f:
				f.write(texte.strip() + '\n')
			kind = a.cible.split(':', 1)[0]
			label = a.titre or texte.strip().splitlines()[0][:60]
			n, _ = add_need(st, 'draft', f'Valider le brouillon ({kind}) « {label} »', ref=did, owner=OWNER_HUMAIN,
			                blocking=True, unblocks=a.unblocks, source=a.frm, done_when=f'draft-sent:{did}')
			if not sous_panneau_agence(st):
				b = cate('panel', 'create', 'browser', url(st, f'/draft/{did}'))['panelId']
				title(b, f"#{n['id']} Brouillon {kind}")
				n['panels'].append(b)
				link(a.frm or st['panels'].get('orchestrator'), b, 'context', 'À valider')
			st['drafts'].append({'id': did, 'needId': n['id'], 'cible': a.cible, 'titre': a.titre, 'statut': 'à valider',
			                     'texte': None, 'hash': None, 'url': None, 'agent': a.frm})
		print(did)
	elif a.action == 'edit':
		texte = (sys.stdin.read() if a.texte == '-' else a.texte).strip()
		if not texte:
			raise Refus('texte vide')
		with tx() as st:
			d = find(st, 'drafts', a.id)
			if d['statut'] != 'à valider':
				raise Refus(f"{a.id} est « {d['statut']} » : seul un brouillon à valider se modifie")
			with open(draft_path(a.id), 'w') as f:
				f.write(texte + '\n')
			d['titre'] = a.titre or d['titre']
			d['modifie'] = time.strftime('%H:%M')
			label = d['titre'] or texte.splitlines()[0][:60]
			find(st, 'needs', d['needId'])['title'] = f"Valider le brouillon ({d['cible'].split(':', 1)[0]}) « {label} »"
	elif a.action == 'show':
		d = find(load(), 'drafts', a.id)
		print(json.dumps({k: d[k] for k in ('cible', 'titre', 'statut', 'texte')}, ensure_ascii=False, indent=1))
	elif a.action == 'sent':
		with tx() as st:
			d = find(st, 'drafts', a.id)
			if d['statut'] != 'envoyer':
				raise Refus(f"{a.id} est « {d['statut']} » : seul le bouton Envoyer de la page le valide")
			d.update(statut='envoyé', url=a.evidence)
			n = close_need(st, d['needId'], 'done', a.evidence)
			apply(st, [('close', p, n['id']) for p in n['panels']])
	elif a.action == 'drop':
		with tx() as st:
			drop_draft(st, a.id)
	return 0


def carte_outil(cible, texte):
	"""Carte d'écriture (spec 012, FR-004) : connecteur connu, outil d'écriture déclaré, écriture ouverte par la politique,
	arguments en objet JSON ; rend le texte canonique (celui que la garde compare à l'appel)."""
	import metiers
	_, ident, outil = cible.split(':', 2)
	try:
		cat = metiers.charger()
	except metiers.Invalide as err:
		raise Refus(f'catalogue des connecteurs refusé : {err}')
	c = metiers.connecteur(cat, ident)
	if c is None:
		raise Refus(f'connecteur inconnu : {ident} (agence pratiques show : connecteurs.lecture et connecteurs.ecriture)')
	if outil not in c['ecriture']:
		raise Refus(f"« {outil} » n'est pas un outil d'écriture déclaré de « {c['nom']} » : aucune carte possible")
	pol = politique(agir=True)
	if ident not in pol['valeurs']['connecteurs.ecriture']:
		nom_cle = pol_schema_nom('connecteurs.ecriture')
		raise Refus(f"écriture fermée pour « {c['nom']} » : seul {nom()} l'ouvre (réglage « {nom_cle} » du panneau agence)")
	try:
		args = json.loads(texte)
	except ValueError:
		args = None
	if not isinstance(args, dict):
		raise Refus("texte d'une carte d'écriture : les arguments de l'outil en objet JSON")
	return metiers.canonique(args)


def pol_schema_nom(cle):
	import pratiques  # voir politique()
	return pratiques.schema()['cles'][cle]['nom']


def drop_draft(st, did):
	d = find(st, 'drafts', did)
	if d['statut'] not in ('à valider', 'envoyer'):
		raise Refus(f"{did} est déjà « {d['statut']} »")
	d['statut'] = 'abandonné'
	n = close_need(st, d['needId'], 'dropped')
	apply(st, [('close', p, n['id']) for p in n['panels']])


def slack_token():
	"""Jeton Slack de l'utilisateur (réglage envoi.slack) : la variable nommée, sinon le fichier .env nommé ; jamais affiché ni copié."""
	import metiers  # lecture de secret commune aux connecteurs (spec 012, FR-006)
	v = politique()['valeurs']
	var, fichier = v['envoi.slack.variable'], v['envoi.slack.fichier']
	jeton = metiers.lire_secret(var, fichier)
	if jeton:
		return jeton
	raise Refus(f"{var} absent de l'environnement" + (f' et de {fichier}' if fichier else ' (réglage envoi.slack.fichier pour un fichier .env)'))


def _slack(method, payload, token):
	req = urllib.request.Request(f'https://slack.com/api/{method}', data=urllib.parse.urlencode(payload).encode(),
	                             headers={'Authorization': f'Bearer {token}'})
	try:
		with urllib.request.urlopen(req, timeout=30) as r:
			return json.load(r)
	except urllib.error.HTTPError as e:
		if e.fp is not None:  # sans corps, close() lève KeyError sous Python 3.9
			e.close()  # la réponse d'erreur tient la connexion : fermée ici, pas au ramasse-miettes
		raise (Refus if e.code < 500 else Incertain)(f'Slack : HTTP {e.code}')  # 4xx : refusé, rien posté
	except urllib.error.URLError as e:
		if isinstance(e.reason, (socket.gaierror, ConnectionRefusedError)):  # rien n'a été émis
			raise Refus(f'Slack injoignable : {e.reason.__class__.__name__}')
		raise Incertain(f'Slack injoignable : {e.reason.__class__.__name__}')
	except (OSError, ValueError, http.client.HTTPException) as e:  # délai, coupure, réponse tronquée ou illisible
		raise Incertain(f'Slack injoignable : {e.__class__.__name__}')


SLACK = _slack


def send_slack(d):
	"""Poste le texte figé avec le jeton Slack de l'utilisateur, réglage envoi.slack (le connecteur MCP ajoute « Envoyé avec Claude ») ; rend le lien."""
	channel = d['cible'].split(':', 1)[1]
	token = slack_token()
	r = SLACK('chat.postMessage', {'channel': channel, 'text': d['texte'], 'unfurl_links': 'false', 'unfurl_media': 'false'}, token)
	if not isinstance(r, dict):
		raise Incertain('Slack : réponse illisible')
	if not r.get('ok'):
		err = r.get('error', 'réponse sans ok')
		# internal_error et fatal_error : Slack dit qu'une partie de l'opération a pu réussir
		raise (Incertain if err in ('internal_error', 'fatal_error') else Refus)(f'Slack : {err}')
	link_url = None
	with contextlib.suppress(Refus):
		link_url = SLACK('chat.getPermalink', {'channel': r.get('channel', channel), 'message_ts': r.get('ts', '')}, token).get('permalink')
	return link_url or f"slack:{channel}:{r.get('ts', '')}"


def branche_de_pr(cible):
	"""Refus si la tête d'une cible pr:<owner/repo>:<base>:<head> n'est pas sur le dépôt ou n'a aucun commit devant la
	base (issue 200). gh illisible pour une autre raison : état inconnu, rien n'est refusé ici."""
	repo, base, head = cible.split(':', 1)[1].split(':')
	code, out, err = RUN(['gh', 'api', f'repos/{repo}/compare/{base}...{head}', '--jq', '.ahead_by'], timeout=GH_TIMEOUT)
	if code != 0 and '404' in (err or out):
		raise Refus(f'branche {head} non poussée sur {repo} : pousse-la avant le brouillon de PR')
	if code == 0 and out.strip() == '0':
		raise Refus(f'aucun commit de {head} devant {base} sur {repo} : rien à proposer')


def brouillons_perimes(snap, now):
	"""{id: raison ou None} des brouillons de PR à valider dont la branche est à relire (un relevé par GH_PERIME au plus,
	hors transaction). La carte affiche la raison sans attendre le clic de l'humain (issue 201)."""
	vus = {}
	for d in snap['drafts']:
		if d['statut'] == 'à valider' and d['cible'].startswith('pr:') and now - d.get('perimeTs', 0) > GH_PERIME:
			try:
				branche_de_pr(d['cible'])
				vus[d['id']] = None
			except Refus as err:
				vus[d['id']] = str(err).split(' : ')[0]
	return vus


def perimes_apply(st, vus, now):
	"""Sous le verrou : note le relevé ; un brouillon qui devient périmé prévient une fois son auteur ou l'orchestrateur."""
	for d in st['drafts']:
		if d['id'] in vus and d['statut'] == 'à valider':
			if vus[d['id']] and vus[d['id']] != d.get('perime'):
				notify(d['agent'] or st['panels'].get('orchestrator'),
				       f"Brouillon {d['id']} périmé : {vus[d['id']]}. Corrige la cause ou retire-le (agence draft drop {d['id']}).")
			d.update(perime=vus[d['id']], perimeTs=now)


def send_gh(d):
	"""Envoie par gh le texte figé ; rend l'URL créée."""
	kind, rest = d['cible'].split(':', 1)
	body = d['texte'] + '\n'
	if kind == 'issue':
		cmd = ['gh', 'issue', 'create', '-R', rest, '--title', d['titre'] or d['texte'].splitlines()[0][:80],
		       '--body-file', '-']
	elif kind == 'pr':
		branche_de_pr(d['cible'])
		repo, base, head = rest.split(':')
		cmd = ['gh', 'pr', 'create', '-R', repo, '--base', base, '--head', head,
		       '--title', d['titre'] or d['texte'].splitlines()[0][:80], '--body-file', '-']
	else:
		repo, num = rest.split('#')
		cmd = ['gh', 'issue', 'comment', num, '-R', repo, '--body-file', '-']
	code, out, err = RUN(cmd, input=body)
	if code != 0:
		raise Refus(f'gh : {(err or out).strip()}')
	return out.strip().splitlines()[-1] if out.strip() else ''


# ---------- questions ----------

def merge_options(methode):
	"""Options d'une question de merge ; methode : livraison.methode de la politique."""
	return [{'label': f'Merger ({methode})', 'detail': f'gh pr merge --{methode}'},
	        {'label': 'Demander des changements', 'detail': "l'agent reprend la PR"}]


CONFLIT = 'conflit avec la base'
MOTIFS = {'DIRTY': CONFLIT, 'BLOCKED': 'revue ou checks requis', 'UNSTABLE': 'checks non verts'}
CHECK_ECHEC = ('FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'ACTION_REQUIRED')
GH_TIMEOUT = 10  # secondes : un gh lent ne doit pas tenir le régisseur
GH_PERIME = 300  # secondes : au-delà, l'état GitHub relevé est ignoré


def gh_frais(q):
	"""État GitHub relevé de la question s'il a moins de GH_PERIME secondes, sinon None (état inconnu)."""
	g = q.get('gh') or {}
	return g if time.time() - g.get('ts', 0) <= GH_PERIME else None


def nom_check(nom):
	"""Nom de check (texte de tiers) : sans caractères de contrôle, 60 caractères au plus."""
	return re.sub(r'\s+', ' ', re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', str(nom))).strip()[:60]


def resume_checks(rollup):
	"""statusCheckRollup -> {'fail': [noms], 'done': terminés, 'total': n} ; None si le champ manque."""
	if not isinstance(rollup, list):
		return None
	fail, done = [], 0
	for c in rollup:
		if not isinstance(c, dict):
			continue
		if 'state' in c:  # StatusContext : SUCCESS, FAILURE, ERROR, PENDING, EXPECTED
			etat, fini = c.get('state'), c.get('state') not in ('PENDING', 'EXPECTED')
		else:  # CheckRun : sans conclusion = pas fini
			etat, fini = c.get('conclusion'), bool(c.get('conclusion'))
		done += fini
		if etat in CHECK_ECHEC:
			fail.append(nom_check(c.get('name') or c.get('context') or '?'))
	return {'fail': fail, 'done': done, 'total': len([c for c in rollup if isinstance(c, dict)])}


def merge_motif(q):
	"""Motif GitHub pour lequel la PR n'est pas mergeable (état frais seulement), sinon None."""
	g = gh_frais(q) or {}
	if g.get('mergeable') == 'CONFLICTING':
		return CONFLIT
	motif, ck = MOTIFS.get(g.get('mergeStateStatus')), g.get('checks')
	if g.get('mergeStateStatus') == 'UNSTABLE' and ck:
		if ck['fail']:
			plus = len(ck['fail']) - 3
			return 'checks en échec : ' + ', '.join(ck['fail'][:3]) + (f' et {plus} autres' if plus > 0 else '')
		if ck['done'] < ck['total']:
			return f"checks en cours ({ck['done']} sur {ck['total']} terminés)"
	return motif


def vise_pr(texte, repo, num, projet):
	"""Le texte cite-t-il la PR repo#num ? « owner/repo#N » et « repo#N » ne visent que ce dépôt ; « #N » et « PR N » nus, celui du projet."""
	for m in re.finditer(rf'(?:(?:([\w.-]+)/)?([\w.-]+))?#{num}(?!\d)|\bPR\s*{num}(?!\d)', texte, re.I):
		owner, name = m.groups()
		if name:
			if (f'{owner}/{name}' if owner else name).lower() == (repo if owner else repo.split('/')[1]).lower():
				return True
		elif projet is None or projet.lower() == repo.lower():
			return True
	return False


def merge_locks(st, q):
	"""Raisons de griser Merger : besoins ouverts qui visent la PR (--unblocks ou --ref), puis motif GitHub."""
	repo, num = q['action'][len('merge:'):].split('#')
	locks = [f"{n['id']} : {n['title']}" for n in st['needs']
	         if n['status'] == 'open' and n['id'] != q['needId']
	         and ((n['kind'] in ('pr', 'issue') and n['ref'] == num and st['ghRepo'] in (None, repo))
	              or vise_pr(n['unblocks'] or '', repo, num, st['ghRepo']))]
	motif = merge_motif(q)
	return locks + [motif] if motif else locks


def merge_fetch(st):
	"""État GitHub des PR proposées au merge ({question: état}), lu HORS transaction ; un échec n'écrase rien."""
	res = {}
	for q in st['questions']:
		if not q['action'] or q['answer'] is not None:
			continue
		repo, num = q['action'][len('merge:'):].split('#')
		code, out, err = RUN(['gh', 'pr', 'view', num, '-R', repo, '--json', 'mergeable,mergeStateStatus,statusCheckRollup'], timeout=GH_TIMEOUT)
		try:
			etat = json.loads(out)
			ck = resume_checks(etat.pop('statusCheckRollup', None))
			res[q['id']] = {**etat, 'ts': time.time(), **({'checks': ck} if ck else {})}
		except (ValueError, TypeError, AttributeError):
			log(f'gh pr view {repo}#{num} : {(err or out).strip()}')
	return res


def merge_apply(st, states):
	for q in st['questions']:
		if q['id'] in states and q['answer'] is None:
			q['gh'] = states[q['id']]


def lire_github(st):
	"""Tout ce que le tour du régisseur lit sur GitHub, hors transaction : (états des besoins, états de merge)."""
	return gh_states(st, gh_needed(st)), merge_fetch(st)


def cmd_ask(a):
	require_cate()
	if not getattr(a, 'interne', False):  # org propose pose sa carte par ici : ce n'est pas l'agent de setup qui pose une question libre
		refuse_setup()
	if a.merge:
		refuse_interlocuteur()
		if not re.match(r'^[\w.-]+/[\w.-]+#\d+$', a.merge):
			raise Refus('--merge attend owner/repo#N')
		v = politique(agir=True)['valeurs']
		for cle, interdit, motif in (('livraison.mode', 'main', 'pas de PR à merger'),
		                             ('livraison.merge', 'dehors', "l'humain merge hors de l'agence")):
			if v[cle] == interdit:
				raise Env(f'pratiques : {cle} = {interdit} : {motif} ; pose la question sans --merge')
		options = merge_options(v['livraison.methode'])
	else:
		options = [dict(zip(('label', 'detail'), (o.split('|', 1) + [''])[:2])) for o in a.option or []]
		if not 2 <= len(options) <= 4:
			raise Refus('2 à 4 options --option "label|effet", la recommandée en premier')
	with tx() as st:
		if not st['port']:
			raise Refus("régisseur non démarré : l'orchestrateur lance d'abord « agence boot »")
		agent = a.frm or st['panels'].get('orchestrator')
		qid = new_id(st, 'q')
		n, _ = add_need(st, 'human', a.question, ref=qid, owner=OWNER_HUMAIN, blocking=True, unblocks=a.unblocks,
		                source=agent)
		if not sous_panneau_agence(st):
			b = cate('panel', 'create', 'browser', url(st, f'/ask/{qid}'))['panelId']
			title(b, f"#{n['id']} Question")
			n['panels'].append(b)
			link(agent, b, 'context', 'Question')
		st['questions'].append({'id': qid, 'needId': n['id'], 'agent': agent, 'question': a.question,
		                        'options': options, 'action': f'merge:{a.merge}' if a.merge else None, 'answer': None})
	print(qid)
	return 0


# ---------- clics (pages du régisseur) ----------

def token_ok(form):
	return secrets.compare_digest((form.get('token') or [''])[0], TOKEN)


def incertain_msg(st, did):
	return ("Envoi Slack incertain : Slack n'a pas répondu clairement, le message est peut-être parti : vérifie le canal avant de renvoyer. "
	        f"Pour renvoyer, ouvre la page du brouillon {url(st, f'/draft/{did}')} : « Envoyer quand même » demande une confirmation distincte.")


def click(path, form):
	"""Effet d'un bouton. Rend (code HTTP, redirection ou message). Le jeton est vérifié par le serveur."""
	m = re.match(r'^/draft/(d\d+)/(send|drop|edit)$', path)
	if m:
		did, action = m.groups()
		with tx() as st:
			d = find(st, 'drafts', did)
			if action == 'edit':
				e = cate('panel', 'create', 'editor', '--file', draft_path(did))['panelId']
				title(e, f"#{d['needId']} Brouillon (texte)")
				find(st, 'needs', d['needId'])['panels'].append(e)
				return 303, f'/draft/{did}'
			if d['statut'] != 'à valider':
				return 409, f"Ce brouillon est déjà « {d['statut']} »."
			if find(st, 'needs', d['needId'])['status'] != 'open':
				return 409, 'Ce brouillon n\'est plus attendu (besoin clos).'
			if action == 'drop':
				drop_draft(st, did)
				note(find(st, 'needs', d['needId']), f'brouillon {did} abandonné', 'clic')
				notify(d['agent'] or st['panels'].get('orchestrator'), f'{nom()} a abandonné le brouillon {did}.')
				return 303, '/'
			with open(draft_path(did)) as f:
				texte = f.read().strip()
			if (form.get('h') or [''])[0] != sha(texte):
				return 409, 'Le texte a changé depuis son affichage : recharge la page, relis, puis Envoyer.'
			kind = d['cible'].split(':', 1)[0]
			if kind == 'slack' and d.get('incertain') and (form.get('confirme') or [''])[0] != '1':
				return 409, incertain_msg(st, did)
			avant = bool(d.get('incertain'))
			if kind == 'slack':  # marqueur écrit AVANT l'appel : un régisseur tué pendant l'appel laisse le brouillon incertain
				d.update(texte=texte, hash=sha(texte), allowed=False, incertain=True)
				dump(st)
			else:
				d.update(statut='envoyer', texte=texte, hash=sha(texte), allowed=False)
			if kind == 'mail':
				note(find(st, 'needs', d['needId']), f"Envoyer cliqué sur {did} ({d['cible']})", 'clic')
				notify(st['panels'].get('orchestrator'),
				       f"{nom()} a cliqué Envoyer sur le brouillon {did} ({d['cible']}). Envoie-le maintenant par l'outil MCP "
				       f"avec exactement le texte de « agence draft show {did} », puis « agence draft sent {did} --evidence <lien> ».")
				return 303, '/'
			if kind == 'outil':  # spec 012 : un appel identique passe, une fois ; l'agent appelle, le régisseur n'appelle aucun MCP
				note(find(st, 'needs', d['needId']), f"Envoyer cliqué sur {did} ({d['cible']})", 'clic')
				notify(d['agent'] or st['panels'].get('orchestrator'),
				       f"{nom()} a validé la carte {did} ({nom_connecteur(d['cible'])}). Appelle l'outil une fois, avec exactement "
				       f"les arguments de « agence draft show {did} », puis « agence draft sent {did} --evidence <résultat> ».")
				return 303, '/'
			try:
				link_url = send_slack(d) if kind == 'slack' else send_gh(d)
			except Refus as e:
				d.update(statut='à valider', texte=None, hash=None)
				if kind != 'slack':
					return 409, f"Envoi refusé, brouillon laissé à valider : {e}"
				if not (isinstance(e, Incertain) or avant):  # issue certaine : le marqueur tombe ; un envoi incertain d'avant reste
					d.pop('incertain', None)
				elif not avant:  # envoi devenu incertain : le régisseur ouvre la page de sortie (un agent ne le peut pas : agence-guard)
					with contextlib.suppress(Refus):
						b = cate('panel', 'create', 'browser', url(st, f'/draft/{did}'))['panelId']
						title(b, f"#{d['needId']} Envoi Slack incertain")
						find(st, 'needs', d['needId'])['panels'].append(b)
						link(st['panels'].get('orchestrator'), b, 'context', 'Envoi incertain')
				note(find(st, 'needs', d['needId']), f"{did} : envoi Slack " + (f'incertain ({e}) : vérifie le canal avant de renvoyer'
				     if isinstance(e, Incertain) else f'refusé ({e})'), 'clic')
				return 409, incertain_msg(st, did) if isinstance(e, Incertain) else f"Envoi refusé, brouillon laissé à valider : {e}"
			d.pop('incertain', None)
			d.update(statut='envoyé', url=link_url)
			note(find(st, 'needs', d['needId']), f'{did} envoyé : {link_url}', 'clic')
			n = close_need(st, d['needId'], 'done', link_url or 'envoyé')
			apply(st, [('close', p, n['id']) for p in n['panels']])
			notify(d['agent'] or st['panels'].get('orchestrator'), f'Brouillon {did} envoyé par {nom()} : {link_url}')
			return 303, '/'
	m = re.match(r'^/wt/(n\d+)/(remove|keep)$', path)
	if m:
		nid, action = m.groups()
		n = find(load(), 'needs', nid)
		wt = n.get('worktree')
		if n['status'] != 'open' or not wt:
			return 409, "Cette proposition n'est plus attendue."
		if action == 'remove':  # git hors transaction ; sans --force, il refuse un worktree modifié ; la branche reste
			if not worktree_ok(gh_repo(load()), wt['path'], wt['branch']):
				return 409, "Le worktree a changé (modifié, ou plus de PR mergée sur son dernier commit) : rien supprimé."
			code, out, err = RUN(['git', '-C', root(), 'worktree', 'remove', wt['path']])
			if code != 0:
				return 409, f"Suppression refusée par git : {(err or out).strip()}"
		with tx() as st:
			n = find(st, 'needs', nid)
			if n['status'] != 'open':
				return 409, "Cette proposition n'est plus attendue."
			if action == 'remove':
				for x in (n, *(x for x in st['needs'] if x['id'] == n['source'])):
					note(x, f"worktree {wt['path']} supprimé (branche {wt['branch']} gardée)", 'clic')
				close_need(st, nid, 'done', f"worktree supprimé : {wt['path']}")
			else:
				note(n, f"worktree {wt['path']} gardé", 'clic')
				close_need(st, nid, 'dropped')
		return 303, '/'
	m = re.match(r'^/orphan/(n\d+)/(close|keep)$', path)
	if m:
		nid, action = m.groups()
		n = find(load(), 'needs', nid)
		o = n.get('orphan')
		if n['status'] != 'open' or not o:
			return 409, "Cette proposition n'est plus attendue."
		if action == 'close':  # sans --discard : Cate refuse un panneau qui perdrait du travail, et le besoin reste ouvert
			try:
				cate('panel', 'close', o['panel'])
			except Refus as err:
				return 409, f'Fermeture refusée par Cate : {err}'
		with tx() as st:
			n = find(st, 'needs', nid)
			if n['status'] != 'open':
				return 409, "Cette proposition n'est plus attendue."
			if action == 'close':
				note(n, f"panneau {o['panel']} fermé", 'clic')
				close_need(st, nid, 'done', f"panneau fermé : {o['panel']}")
			else:
				note(n, f"panneau {o['panel']} gardé", 'clic')
				close_need(st, nid, 'dropped')
				st['orphanGardes'].append(o['panel'])
		return 303, '/'
	m = re.match(r'^/pratiques/(set|unset|preset)$', path)
	if m:
		return click_pratiques(m.group(1), form)
	m = re.match(r'^/setup/(q\d+)/appliquer$', path)
	if m:
		return click_setup(m.group(1))
	m = re.match(r'^/setup/(q\d+)/ouvrir$', path)
	if m:
		return click_ajuster(m.group(1))
	if path == '/setup/ouvrir':
		ouvrir_setup((form.get('panneau') or [''])[0] or None, (form.get('phrase') or [''])[0].strip() or None)
		return 303, '/'
	if path == '/setup/fermer':
		fermer_setup()
		return 303, '/'
	m = re.match(r'^/ask/(q\d+)$', path)
	if m:
		qid = m.group(1)
		if 'clics' in find(load(), 'questions', qid):
			return click_carte(qid, form)
		with tx() as st:
			q = find(st, 'questions', qid)
			if q['answer'] is not None:
				return 409, 'Question déjà répondue.'
			libre = (form.get('libre') or [''])[0].strip()
			choice = (form.get('choice') or [''])[0]
			if choice == 'rebase' and q['action'] and not libre:  # conflit : l'orchestrateur fait rebaser, pas de merge
				q['answer'] = 'Demander le rebase'
				n = close_need(st, q['needId'], 'done', f"réponse : {q['answer']}")
				note(n, f"Demander le rebase cliqué ({merge_motif(q) or 'à jour'})", 'clic')
				apply(st, [('close', p, n['id']) for p in n['panels']])
				notify(st['panels'].get('orchestrator'), f"{nom()} demande le rebase de {q['action'][len('merge:'):]} "
				       f"({merge_motif(q) or 'à jour'}) : fais-la rebaser par un agent, puis repose agence ask --merge.")
				return 303, '/'
			if libre:
				answer = libre
			elif choice.isdigit() and int(choice) < len(q['options']):
				answer = q['options'][int(choice)]['label']
			else:
				return 400, 'Écris une réponse ou choisis une option.'
			evidence = f'réponse : {answer}'
			forced = None
			if q['action'] and (choice != '0' or libre):  # un merge refusé (spec 015, FR-020)
				evenement(st, 'merge', 'un second merge est refusé en 24 h : revoir la relecture ou la livraison ?')
			elif not q['action'] and verdict_detection(answer) == 'oui':
				carte_ajuster(st, answer)
			if q['action'] and choice == '0' and not libre:
				locks = merge_locks(st, q)
				if locks and (form.get('force') or [''])[0] != '1':
					return 409, 'Merge grisé : ' + ' ; '.join(locks) + ' (« Merger quand même » pour passer outre).'
				forced = locks
				try:
					methode = politique(agir=True)['valeurs']['livraison.methode']
				except Env as err:
					return 409, f'Merge refusé : {err}'
				repo, num = q['action'][len('merge:'):].split('#')
				code, out, err = RUN(['gh', 'pr', 'merge', num, '-R', repo, f'--{methode}'])
				if code != 0:
					return 409, f"Merge refusé : {(err or out).strip()}"
				evidence = f'https://github.com/{repo}/pull/{num}'
			q['answer'] = answer
			n = close_need(st, q['needId'], 'done', evidence)
			note(n, f"réponse à « {q['question']} » : {answer}", 'clic')
			if forced:
				note(n, 'Merger quand même malgré : ' + ' ; '.join(forced), 'clic')
			apply(st, [('close', p, n['id']) for p in n['panels']])
			msg = f"Réponse de {nom()} à « {q['question']} » : {answer}"
			notify(q['agent'], msg)
			orch = st['panels'].get('orchestrator')
			if orch and orch != q['agent']:  # l'orchestrateur garde la décision après un /clear
				notify(orch, f"{msg} (question de {st['titles'].get(q['agent'], q['agent'])})")
			return 303, '/'
	m = re.match(r'^/perm/(n\d+)/(oui|non)$', path)
	if m:
		return click_perm(*m.groups())
	if path == '/fiches/lancer':
		return click_lancer((form.get('ids') or [''])[0].split(','))
	if re.match(r'^/(decision/D[1-9]\d*/(valider|rejeter)|fiche/F[1-9]\d*/(relancer|abandonner)|lentille/F[1-9]\d*/eclairer)$', path):
		return click_registre(path)
	if re.match(r'^/besoin/n\d+/preuve/[\w.-]+/(valide|attendre)$', path):
		return click_preuve(path)
	if re.match(r'^/besoin/n\d+/jeter$', path):
		return click_jeter(path)
	return 404, 'Action inconnue.'


# ---------- registre au clic et revue de cap (spec 010, lot 6) ----------

def poser_carte(st, question, options, clics, **champs):
	"""Question du régisseur à l'humain (QuestionCard) dont l'option i mène au clic clics[i] ('' : fermer la carte).
	clics peut être une fonction de l'id de la carte ; champs s'ajoutent à la question (agent, setup...)."""
	qid = new_id(st, 'q')
	n, _ = add_need(st, 'human', question, ref=qid, owner=OWNER_HUMAIN)
	st['questions'].append({'id': qid, 'needId': n['id'], 'agent': None, 'question': question, 'options': options,
	                        'action': None, 'answer': None, 'clics': clics(qid) if callable(clics) else clics, **champs})
	return qid


def fermer_carte(st, q, reponse, statut='done'):
	q['answer'] = reponse
	close_need(st, q['needId'], statut, f'réponse : {reponse}')


def carte_decision(st, d, x):
	"""Carte d'une décision proposée : Valider (active, révoque les actives qu'elle invalide), Rejeter."""
	import backlog  # voir registres()
	rev = ', '.join(f"{y['id']} ({y['objet']})" for y in backlog.revoquees(d, x))
	marque = ' structurante' if x['structurante'] else ''
	poser_carte(st, f"Décision{marque} {x['id']} : {x['objet']} ; pourquoi : {x['pourquoi']}" + (f' ; révoque {rev}' if rev else ''),
	            [{'label': 'Valider', 'detail': 'active : elle fait foi' + (f', révoque {rev}' if rev else '')},
	             {'label': 'Rejeter', 'detail': 'rejetée : rien ne change'}],
	            [f"/decision/{x['id']}/valider", f"/decision/{x['id']}/rejeter"])


def lentilles_vues(st):
	"""Ids des fiches déjà éclairées ou dont la lentille tourne : un besoin lentille ouvert ou fait les nomme."""
	return {n['ref'].split(':', 1)[1] for n in st['needs'] if n['kind'] == 'lentille' and n['status'] in ('open', 'done')}


def carte_eclairer(st, fiches, motif, demande=False):
	"""Carte « Éclairer » (lot 8) : une option par fiche ; son clic demande une lentille à l'orchestrateur. Aucune fiche : rien.
	Une fiche déjà éclairée ou en cours de lentille n'est pas reproposée (issue 202), sauf à la demande de l'humain."""
	if not demande:
		vues = lentilles_vues(st)
		fiches = [f for f in fiches if f['id'] not in vues]
	if fiches:
		poser_carte(st, f"Éclairer : {motif} ; une lentille (angle imposé, agent à contexte vierge qui ne reçoit que la fiche) "
		            'propose sans trancher', [{'label': f"Éclairer {f['id']}", 'detail': f['titre']} for f in fiches]
		            + [{'label': 'Vu', 'detail': 'fermer sans lentille'}], [f"/lentille/{f['id']}/eclairer" for f in fiches] + [''])


def carte_ouverte(st, path):
	"""Une carte encore ouverte propose ce clic : un POST nu ou rejoué n'agit pas."""
	return any(q['answer'] is None and path in (q.get('clics') or []) for q in st['questions'])


def pr_du_besoin(n):
	"""Numéro de la PR rattachée au besoin (pr-merged:N ou ci-green:N), sinon None."""
	import pratiques  # voir politique()
	return next((arg for nom, arg in pratiques.conditions(n['doneWhen']) if nom in ('pr-merged', 'ci-green') and arg),
	            None) if fin_lisible(n) else None


def worktree_sale(path):
	"""Vrai si le worktree porte des modifications non commitées (ou si git ne sait pas le dire) : il n'est jamais retiré."""
	code, out, _ = RUN(['git', '-C', path, 'status', '--porcelain'])
	return code != 0 or bool(out.strip())


def carte_jeter(st, n):
	"""Carte « Jeter » d'un besoin (spec 013, lot 7, #174) : Jeter agit au clic, Garder la ferme. Un worktree avec des
	modifications non commitées est nommé dans la carte : le clic le garde."""
	pr, fiche = pr_du_besoin(n), (n['ref'] or '').removeprefix('fiche:') if (n['ref'] or '').startswith('fiche:') else None
	sales = [os.path.basename(p) for p, _ in worktrees_du_besoin(n['id']) if worktree_sale(p)]
	poser_carte(st, f"Jeter le travail de {n['id']} « {n['title']} » : " + (f'PR #{pr} fermée sans merge, ' if pr else '')
	            + 'worktrees propres du besoin retirés'
	            + (f" ({', '.join(sales)} gardé : modifications non commitées)" if sales else '')
	            + (f', fiche {fiche} remise en discussion' if fiche else '') + ' ; la branche reste',
	            [{'label': 'Jeter', 'detail': 'refusé si la PR est déjà mergée'}, {'label': 'Garder', 'detail': 'rien ne change'}],
	            [f"/besoin/{n['id']}/jeter", ''])


def click_jeter(path):
	"""Clic « Jeter » : gh et git hors transaction, puis fiche, besoin et carte sous le verrou. PR mergée : 409, rien jeté."""
	import backlog  # voir registres()
	nid, st = path.split('/')[2], load()
	if not carte_ouverte(st, path):
		return 409, 'Aucune carte ouverte ne propose ce clic : rien jeté.'
	n = find(st, 'needs', nid)
	if n['status'] != 'open':
		return 409, f"{nid} est {n['status']} : rien jeté."
	pr = pr_du_besoin(n)
	fait = []
	if pr:
		repo = gh_repo(st)
		code, out, err = RUN(['gh', 'pr', 'view', pr, '-R', repo, '--json', 'state'], timeout=GH_TIMEOUT)
		try:
			etat = json.loads(out)['state']
		except (ValueError, TypeError, KeyError):
			return 409, f'État de la PR #{pr} illisible : rien jeté.'
		if etat == 'MERGED':
			return 409, f'PR #{pr} déjà mergée : rien jeté.'
		if etat == 'OPEN':
			code, out, err = RUN(['gh', 'pr', 'close', pr, '-R', repo], timeout=GH_TIMEOUT)
			if code:
				return 409, f'gh refuse de fermer la PR #{pr} : {(err or out).strip()[:200]} ; rien jeté.'
		fait.append(f'PR #{pr} fermée')
	for wt, branche in worktrees_du_besoin(nid):
		if worktree_sale(wt):
			fait.append(f'worktree {os.path.basename(wt)} gardé : modifications non commitées')
			continue
		code, out, err = RUN(['git', '-C', root(), 'worktree', 'remove', wt])  # sans --force : git refuse aussi un worktree sale
		fait.append(f'worktree {os.path.basename(wt)} retiré (branche {branche} gardée)' if code == 0 else
		            f'worktree {os.path.basename(wt)} non retiré : {(err or out).strip()[:200]}')
	with tx() as st:
		n = find(st, 'needs', nid)
		if (n['ref'] or '').startswith('fiche:'):
			r, erreur = registres_sous_verrou()
			f = None if erreur else next((f for f in r['backlog']['fiches'] if f['id'] == n['ref'][len('fiche:'):]), None)
			if f and f['etat'] == 'lancée' and f['besoin'] == nid:
				backlog.noter(r['backlog'], f['id'], f'travail jeté (besoin {nid}), remise en discussion', now_iso(), par='clic')
				f.update(etat='discussion', besoin=None)
				ecrire_backlog(st, r)
				fait.append(f"fiche {f['id']} en discussion")
		texte = ' ; '.join(fait) or 'rien à fermer'
		note(n, f'Jeter cliqué : {texte}', 'clic')
		if n['status'] == 'open':
			close_need(st, nid, 'dropped', texte)
			apply(st, [('close', p, nid) for p in n['panels']])
		for q in st['questions']:
			if q['answer'] is None and path in (q.get('clics') or []):
				fermer_carte(st, q, f'Jeter : {texte}')
		notify(st['panels'].get('orchestrator'), f'{nom()} a jeté le travail de {nid} : {texte}.')
	return 303, '/'


def quitter_ponctuel(st, cles):
	"""La valeur choisie s'applique (spec 008 FR-010) : les clés réglées quittent la couche ponctuelle ; True si l'une y était."""
	return bool([k for k in cles if st['ponctuel'].pop(k, None) is not None])


def retirer_reglage(pratiques, st, racine, home, cle, dev):
	"""unset, route et CLI : une clé ponctuelle revient au réglage du workspace (la couche seule, fichier intact) ;
	sinon la clé quitte le fichier. Rend le fichier écrit, ou None."""
	if cle in st['ponctuel']:
		st['ponctuel'].pop(cle)
		return None
	return pratiques.retirer(racine, home, cle, dev, st['ponctuel'])


def ouvrir_setup(panneau=None, phrase=None):
	"""Un seul agent de setup par projet (spec 015, FR-012) : l'enregistré vivant, sinon le vivant de son titre, sinon un
	neuf (skill setup, modèle de l'interlocuteur), enregistré dès sa création et relié au panneau agence. Rend son panneau."""
	live = live_rows()
	if live is None:
		raise Refus('cate panel list illisible')
	with tx() as st:
		p = st['panels']
		if p.get('setup') in live:
			if phrase:  # il tourne : la phrase lui est remise, pas de second agent
				notify(p['setup'], f"{nom()} demande : {phrase}")
			return p['setup']
		p['setup'] = adopt(live, SETUP, 'terminal')
		if not p['setup']:
			modele = politique(st=st)['valeurs']['modele.interlocuteur']  # null : défaut de la CLI (FR-014)
			p['setup'] = cate('agent', 'start', '--agent', 'claude-code', '--title', SETUP, *(['--model', modele] if modele else []),
			                  SETUP_PROMPT + (f' {phrase}' if phrase else ''))['panelId']
		link(p['setup'], panneau or p.get('orchestrator'), 'context', 'Setup')
		return p['setup']


def fermer_setup():
	"""Fin d'une conversation de setup (FR-010, FR-011) : le panneau de l'agent se ferme, il n'est plus enregistré."""
	with tx() as st:
		setup = st['panels'].pop('setup', None)
	if setup:
		with contextlib.suppress(Refus):  # déjà fermé : rien à faire
			cate('panel', 'close', setup, '--discard')


def click_setup(qid):
	"""Appliquer (ou Noter) sur une carte de setup (FR-006, FR-017, FR-018) : le régisseur revalide la proposition de la carte,
	refuse qu'elle soit périmée, puis écrit les réglages par la même fonction que le formulaire et la mémoire dans le même clic."""
	import pratiques  # voir politique()
	import setup
	racine, home = root(), os.environ.get('HOME')
	with tx() as st:
		q = find(st, 'questions', qid)
		if q.get('setup') != 'pratiques':
			return 404, 'Action inconnue.'
		if q['answer'] is not None:
			return 409, 'Question déjà répondue.'
		try:
			prop = setup.lire_proposition(q['proposition'])
			paires = list(prop['valeurs'].items())
			reglages = bool(prop['preset'] or paires)
			actuel = pratiques.verifier(racine, home, st['ponctuel'])
			perimee = [cle for cle, avant in (q.get('base') or {}).items() if (actuel['preset'] if cle == 'preset' else actuel['valeurs'][cle]) != avant]
			if perimee:  # la carte se ferme : l'agent reproposera sur l'état courant, rien n'est écrasé
				fermer_carte(st, q, 'Périmée', 'dropped')
				notify(q.get('agent'), 'La carte est périmée : les réglages ont changé depuis la proposition. Relis agence pratiques show --json et reproposes-en une.')
				return 409, 'Refusé : les réglages ont changé depuis la proposition. Rien n\'est écrit ; l\'agent la reprend sur l\'état courant.'
			memoire, _ = setup.lire(racine)
			neuve = setup.fusionner(memoire, prop, jour())  # avant toute écriture : un refus ne laisse rien à moitié fait
			if reglages:
				pratiques.appliquer(racine, home, prop['preset'], paires, ecrire=True, ponctuel=st['ponctuel'])
		except (setup.Invalide, pratiques.Invalide) as err:
			return 400, getattr(err, 'phrase', None) or str(err)
		setup.ecrire(racine, neuve)
		if reglages:
			quitter_ponctuel(st, [cle for cle, _ in paires] + list(pratiques.posees_par_preset(prop['preset'])))
		st['pratiques'] = publier(politique(st=st))
		label = q['options'][0]['label']
		note(find(st, 'needs', q['needId']), f'{label} cliqué : ' + ('réglages et mémoire écrits' if reglages else 'mémoire écrite'), 'clic')
		fermer_carte(st, q, label)
		notify(q.get('agent'), f"{nom()} a cliqué « {label} » : c'est écrit.")
	return 303, '/'


def departager(phrase):
	"""Texte ambigu (FR-022) : Qwen local (skill local-llm, 0 €, rien ne sort du Mac) répond OUI ou NON sur la seule phrase.
	Binaire absent, erreur ou autre sortie : NON, aucune carte."""
	code, out, _ = RUN(['local-llm', "Réponds par OUI ou NON seulement : cette phrase demande-t-elle de changer un réglage de travail "
	                    "d'une équipe d'agents (plafond d'agents, relecture, livraison, orga, objet du projet) ?"], input=phrase, timeout=30)
	return code == 0 and out.strip() == 'OUI'


def carte_ajuster(st, texte):
	"""Carte « Ajuster le setup ? » (FR-020, FR-023, FR-024) sous le verrou : Ouvrir avec la phrase ouvre l'agent de setup au clic,
	Ignorer la ferme. Rend son id, ou None (anti-spam, secret). N'écrit ni réglage ni mémoire, n'ouvre rien."""
	import detection
	import setup
	phrase = ' '.join((texte or '').split())[:300]
	maintenant = time.time()
	cartes = [q for q in st['questions'] if q.get('setup') == 'ajuster']
	if not phrase or setup.secret_apparent(phrase) or detection.refus_anti_spam(cartes, phrase, maintenant):
		return None
	return poser_carte(st, f'Ajuster le setup ? « {phrase} »',
	                   [{'label': 'Ouvrir avec la phrase', 'detail': "ouvre l'agent de setup avec cette phrase ; il propose, rien n'est écrit sans ton clic"},
	                    {'label': 'Ignorer', 'detail': "rien ne s'ouvre"}],
	                   lambda q: [f'/setup/{q}/ouvrir', ''], setup='ajuster', phrase=phrase, ts=maintenant)


def evenement(st, genre, texte):
	"""Signal du régisseur (FR-022) : un événement d'un genre compte à sa deuxième occurrence en 24 h, puis pose la carte (une par jour et par phrase)."""
	import detection
	vus = st.setdefault('detection', {}).setdefault(genre, [])
	maintenant = time.time()
	vus.append(maintenant)
	assez, vus[:] = detection.occurrence_suffisante(vus, maintenant)
	return carte_ajuster(st, f'{texte} (le {jour()})') if assez else None


def verdict_detection(texte):
	"""La règle déterministe sur le texte : oui, ambigu ou non, d'après les mots de réglage et les clés du schéma."""
	import detection
	import pratiques
	return detection.decider(texte, {cle: spec['nom'] for cle, spec in pratiques.schema()['cles'].items()})


def detecter(texte):
	"""`agence setup --detecte "<texte>"` : règle déterministe, Qwen local seulement pour départager, puis la carte. Rien ne s'ouvre."""
	verdict = verdict_detection(texte)
	if verdict == 'ambigu' and departager(' '.join(texte.split())[:300]):
		verdict = 'oui'
	with tx() as st:
		qid = carte_ajuster(st, texte) if verdict == 'oui' else None
	print(f'carte {qid} posée : « Ajuster le setup ? », rien ne s\'ouvre sans ton clic' if qid else 'aucune carte')
	return 0


def click_ajuster(qid):
	"""Ouvrir avec la phrase (FR-020) : le clic de l'humain ouvre l'agent de setup avec la phrase de la carte, puis la ferme.
	Une carte déjà répondue ou inconnue n'ouvre rien."""
	st = load()
	q = next((q for q in st['questions'] if q['id'] == qid and q.get('setup') == 'ajuster'), None)
	if q is None:
		return 404, 'Action inconnue.'
	if q['answer'] is not None or not carte_ouverte(st, f'/setup/{qid}/ouvrir'):
		return 409, 'Question déjà répondue.'
	ouvrir_setup(None, q['phrase'])
	with tx() as st:
		q = find(st, 'questions', qid)
		if q['answer'] is None:
			note(find(st, 'needs', q['needId']), 'Ouvrir avec la phrase cliqué : agent de setup ouvert', 'clic')
			fermer_carte(st, q, 'Ouvrir avec la phrase')
	return 303, '/'


def click_pratiques(action, form):
	"""Formulaire du panneau (spec 008 FR-004) : mêmes fonctions, même verrou que `agence pratiques` ; le fichier visé suit
	la portée de la clé. Refus : 400 et la phrase simple. La vue est republiée aussitôt, sans attendre le tour."""
	import pratiques  # voir politique()
	racine, home = root(), os.environ.get('HOME')
	un = lambda k: (form.get(k) or [''])[0]  # noqa: E731
	with tx() as st:
		try:
			if action == 'set':
				cles, vals = form.get('cle') or [], form.get('valeur') or []
				paires = list(zip(cles, map(pratiques.lire_valeur, vals))) if len(cles) == len(vals) else []
				pratiques.regler_plusieurs(racine, home, paires, ponctuel=st['ponctuel'])
				quitter_ponctuel(st, [cle for cle, _ in paires])
			elif action == 'unset':
				retirer_reglage(pratiques, st, racine, home, un('cle'), None)
			else:
				pratiques.poser_preset(racine, home, un('nom'), remplacer=un('remplacer') == '1', ponctuel=st['ponctuel'])
				quitter_ponctuel(st, pratiques.posees_par_preset(un('nom')))
		except pratiques.Invalide as err:
			return 400, err.phrase
		st['pratiques'] = publier(politique(st=st))
	return 303, '/'


def click_carte(qid, form):
	"""Option d'une carte du régisseur : son clic, ou '' (Vu) qui la ferme ; None : déjà fait."""
	with tx() as st:
		q = find(st, 'questions', qid)
		choice = (form.get('choice') or [''])[0]
		if q['answer'] is not None:
			return 409, 'Question déjà répondue.'
		if not (choice.isdigit() and int(choice) < len(q['clics'])):
			return 400, 'Choisis une option : cette carte agit au clic.'
		cible, label = q['clics'][int(choice)], q['options'][int(choice)]['label']
		if cible is None:
			return 409, f'{label} : déjà fait.'
		if not cible:
			note(find(st, 'needs', q['needId']), f'{label} cliqué', 'clic')
			fermer_carte(st, q, label)
			if q.get('agent'):  # une carte d'agent (setup) : il apprend le refus, rien n'a été écrit
				notify(q['agent'], f"{nom()} a cliqué « {label} » sur « {q['question'].splitlines()[0]} » : rien n'est écrit.")
			return 303, '/'
	return click(cible, {})  # la route du clic proposé, comme un POST direct


def click_registre(path):
	"""Clic sur le registre ou le backlog : /decision/<id>/valider|rejeter, /fiche/<id>/relancer|abandonner. Les cartes
	ouvertes qui proposaient ce clic le notent et grisent les options de l'objet ; sans option restante, elles ferment."""
	import backlog  # voir registres()
	_, genre, oid, choix = path.split('/')
	with tx() as st:
		r, erreur = registres_sous_verrou()
		if erreur:
			return 409, f'{erreur} : rien changé.'
		try:
			if genre == 'decision':
				ids = backlog.decider(r['decisions'], oid, choix)
				fait = f"{oid} {'active' if choix == 'valider' else 'rejetée'}" + (f", {', '.join(ids[1:])} révoquée(s)" if ids[1:] else '')
			elif genre == 'lentille':
				if backlog.trouver(r['backlog']['fiches'], oid)['etat'] in backlog.TERMINAUX:
					raise backlog.Refus(f'{oid} est terminée')
				if not carte_ouverte(st, path):
					raise backlog.Refus(f'aucune carte ouverte ne propose ce clic sur {oid}')  # POST nu ou rejoué
				fait = f'lentille demandée sur {oid}'
			else:
				backlog.reviser(r['backlog'], oid, choix, now_iso())
				fait = f"{oid} {'relancée' if choix == 'relancer' else 'abandonnée'}"
		except backlog.Refus as err:
			return 409, f'{err} : rien changé.'
		for q in st['questions']:
			if q['answer'] is None and path in (q.get('clics') or []):
				note(find(st, 'needs', q['needId']), f"{q['options'][q['clics'].index(path)]['label']} cliqué : {fait}", 'clic')
				q['clics'] = [None if c and c.split('/')[2] == oid else c for c in q['clics']]
				if not any(q['clics']):
					fermer_carte(st, q, fait)
		if genre == 'decision' and st['panels'].get('interlocuteur'):
			notify(st['panels']['interlocuteur'], f'Registre, clic de {nom()} : {fait}.')
		if genre == 'lentille':  # le clic de l'humain est le seul déclencheur ; l'orchestrateur lance, le régisseur jamais
			# le besoin jetable naît du clic : l'agent s'y rattache sans carte ni question à l'humain (issue 211)
			n, _ = add_need(st, 'lentille', f'Lentille sur {oid}', ref=f'lentille:{oid}', source=st['panels'].get('orchestrator'))
			notify(st['panels'].get('orchestrator'),
			       f"{nom()} demande une lentille sur {oid} : agence lentille {oid} --hasard --json donne nom, modèle et brief ; "
			       f"lance un agent à contexte vierge avec ce brief seul, rattache-le au besoin déjà créé (agence need panel {n['id']} <panelId>), "
			       f"attache sa proposition par agence fiche note {oid} \"lentille <nom> : ...\", puis ferme son panneau : "
			       f"le besoin se clôt seul à la note. Elle propose, ne tranche rien.")
			dump(st)
			return 303, '/'
		x = backlog.trouver(r['decisions']['decisions'], oid) if genre == 'decision' else None
		if x and x['structurante'] and x['statut'] == 'active':
			carte_eclairer(st, [f for f in r['backlog']['fiches'] if oid in f['decisions'] and f['etat'] not in backlog.TERMINAUX],
			               f"{oid} {x['objet']} est structurante")
		dump(st)
		backlog.ecrire(root(), 'decisions.json' if genre == 'decision' else 'backlog.json', r['decisions' if genre == 'decision' else 'backlog'])
	return 303, '/'


def revue_tour(st, r, maintenant):
	"""Tour du régisseur, sous le verrou : revue de cap due (7 jours après la précédente, sinon après la première fiche) :
	derniereRevue posée, une carte unique si quelque chose dérive ; la carte précédente restée ouverte est remplacée."""
	import backlog  # voir registres()
	b = r['backlog']
	if not backlog.revue_due(b['derniereRevue'], min((f['creee'] for f in b['fiches']), default=None), maintenant):
		return
	b['derniereRevue'] = maintenant
	c = backlog.revue(b, r['decisions'], maintenant)
	if not c:
		return
	for q in st['questions']:
		if q['answer'] is None and 'clics' in q and q['question'].startswith('Revue de cap'):  # la carte du régisseur, jamais une question d'agent
			fermer_carte(st, q, 'remplacée par la revue suivante', 'dropped')
	parties = [('en discussion depuis plus de 14 jours', [f['id'] for f in c['perimees']]),
	           ('décisions structurantes de la semaine', [f"{x['id']} {x['objet']}" for x in c['structurantes']]),
	           ('vision hors référentiel', [f"{f['id']} ({f['vision']})" for f in c['horsVision']])]
	fs = c['perimees']
	poser_carte(st, 'Revue de cap : ' + ' ; '.join(f"{t} : {', '.join(xs)}" for t, xs in parties if xs),
	            [{'label': f"{v} {f['id']}", 'detail': f['titre']} for f in fs for v in ('Relancer', 'Abandonner')]
	            + [{'label': 'Vu', 'detail': 'fermer la revue'}],
	            [f"/fiche/{f['id']}/{v}" for f in fs for v in ('relancer', 'abandonner')] + [''])


# ---------- clic « Lancer » et fiches au tour (spec 010, lot 4) ----------

def jetons_besoin(n):
	"""Jetons cumulés des panneaux du besoin (dernier relevé par panneau), None tant qu'aucun n'a été lu."""
	lus = [j for j in (n.get('jetonsParPanneau') or {}).values() if j is not None]
	return sum(lus) if lus else None


def jetons(v):
	return f'{round(v):,}'.replace(',', ' ')


def place_libre(st):
	"""agents.max moins les vivants du dernier tour et les besoins de fiche qu'aucun panneau n'a encore pris."""
	# ponytail: un agent rattaché depuis le dernier tour n'est compté qu'au tour suivant ; compter par cate agent list si ça déborde
	attendus = [n for n in st['needs'] if n['status'] == 'open' and (n['ref'] or '').startswith('fiche:') and not n['panels']]
	return plafond(st) - st['agentsActive'] - st['agentsWaiting'] - len(attendus)


def plan_lancement(st, fiches, lot):
	"""Le seul calcul du plan de lancement (CLI, clic Lancer, vue du panneau) : lot contre les fiches faites et lancées."""
	import backlog  # voir registres()
	return backlog.plan(lot, {f['id'] for f in fiches if f['etat'] == 'faite'}, place_libre(st), plafond(st),
	                    occupees=[f for f in fiches if f['etat'] == 'lancée'])


def lancer_fiches(st, r, ids, entete):
	"""Sous le verrou : plan des prêtes ids contre les lancées ; un besoin par fiche qui part (fiche lancée, journal),
	les autres restent dans le lot avec leur motif ; un seul message à l'orchestrateur, seulement si une fiche part."""
	import backlog  # voir registres()
	b, maintenant = r['backlog'], now_iso()
	par_id = {f['id']: f for f in b['fiches']}
	p = plan_lancement(st, b['fiches'], [par_id[i] for i in ids])
	briefs = []
	for fid in p['part']:
		f = par_id[fid]
		n, _ = add_need(st, 'task', f['titre'], ref=f'fiche:{fid}', done_when=f['preuve'],
		                model=f['modele'])
		note(n, f'fiche {fid} lancée au clic', 'clic')
		backlog.noter(b, fid, f"lancée (besoin {n['id']})", maintenant, par='clic')
		f.update(etat='lancée', besoin=n['id'])
		briefs.append(f"{backlog.brief(f, r['decisions']['decisions'], valeurs(st)['plan.validation'], connecteurs_en_ecriture(valeurs(st)))}"
		              f"\nbesoin {n['id']}")
	st['lot'] = [i for i in dict.fromkeys(st['lot'] + list(ids)) if i not in p['part']]
	if briefs:
		attentes = ', '.join(f'{i} ({m})' for i, m in p['attente'].items()) or 'aucune'
		apply(st, [('notify', st['panels'].get('orchestrator'),
		            f"{entete} : vague 1 : {', '.join(p['part'])} ; en attente : {attentes}. Lance la vague telle quelle "
		            "(skill orchestrateur, section Lancer) : un agent par besoin, puis agence need panel <besoin> <panneau>.\n\n"
		            + '\n\n'.join(briefs))])


def vue_backlog(st, r, erreur=None):
	"""Champ `backlog` de l'état, lu tel quel par le panneau agence (fixtures/vue-backlog.json) : fiches, plan des
	prêtes contre les lancées, erreur de fichier. consomme : jetons du besoin de la fiche, None sans mesure."""
	import backlog  # voir registres()
	if erreur:
		return {'fiches': [], 'vagues': [], 'attentes': {}, 'enFile': [], 'erreur': erreur}
	fs, needs = r['backlog']['fiches'], {n['id']: n for n in st['needs']}
	prêtes = {f['id'] for f in fs if f['etat'] == 'prête'}
	p = plan_lancement(st, fs, [f for f in fs if f['etat'] == 'prête'])
	return {'fiches': [{**{k: f[k] for k in ('id', 'titre', 'etat', 'priorite')},
	                    'consomme': jetons_besoin(needs[f['besoin']]) if f['besoin'] in needs else None} for f in fs],
	        'vagues': p['vagues'], 'attentes': p['attente'], 'enFile': [i for i in st['lot'] if i in prêtes], 'erreur': None}


def registres_sous_verrou():
	"""(registres, None) ou (None, motif) : backlog et registre lus sous le verrou que tx() tient déjà."""
	import backlog  # voir registres()
	try:
		return backlog.charger(root()), None
	except backlog.Invalide as err:
		return None, str(err)


def ecrire_backlog(st, r):
	"""L'état d'abord : un arrêt entre les deux laisse des besoins sans fiche lancée, qu'add_need rend au clic suivant."""
	import backlog  # voir registres()
	dump(st)
	backlog.ecrire(root(), 'backlog.json', r['backlog'])


def click_lancer(ids):
	"""« Lancer » sur des fiches prêtes (FR-003) : refus sans rien créer si une n'est plus prête (double clic) ; une prête déjà en file est sautée."""
	if not all(re.fullmatch(r'F[1-9]\d*', i) for i in ids):
		return 400, 'Fiches attendues : ids=F1,F2.'
	with tx() as st:
		r, erreur = registres_sous_verrou()
		if erreur:
			st['backlog'] = vue_backlog(st, None, erreur)
			return 409, f'{erreur} : rien lancé.'
		etats = {f['id']: f['etat'] for f in r['backlog']['fiches']}
		refus = [f"{i} {'introuvable' if i not in etats else 'est ' + etats[i]}" for i in dict.fromkeys(ids) if etats.get(i) != 'prête']
		if refus:
			return 409, f"{' ; '.join(refus)} : rien lancé."
		en_file = [i for i in dict.fromkeys(ids) if i in st['lot']]  # prêtes déjà en file : sautées, pas un refus
		saute = f"{', '.join(en_file)} déjà en file, sautée{'s' * (len(en_file) > 1)}"
		libres = [i for i in ids if i not in en_file]
		if not libres:
			return 409, f'{saute} : rien lancé.'
		lancer_fiches(st, r, libres, f'Lancer, clic de {nom()}')
		st['backlog'] = vue_backlog(st, r)
		ecrire_backlog(st, r)
	return (200, f'{saute}.') if en_file else (303, '/')


def preuve_a_l_abandon(st, n):
	"""(fait, manques) d'un besoin abandonné, lu sur GitHub maintenant. Seule une condition de PR mergée ou d'issue
	fermée peut le dire fait ; les conditions humaines ne comptent plus. Sans telle condition : (False, []).
	ponytail: un appel gh sous le verrou, une seule fois par fiche abandonnée ; hors verrou si les abandons se multiplient."""
	import pratiques  # voir politique()
	if not fin_lisible(n) or not any(nom in ('pr-merged', 'issue-closed') for nom, _ in pratiques.conditions(n['doneWhen'])):
		return False, []
	return fin(n, gh_states(st, sorted(nums_fin(n), key=int)), evidence=True)


def fiches_tour(st):
	"""Tour du régisseur, sous le verrou : besoin done, fiche faite ; dropped, fiche prête (nouveau clic) ; le lot cliqué
	part quand une place se libère ; vue publiée. Fichier invalide : erreur publiée, rien lancé."""
	import backlog  # voir registres()
	r, erreur = registres_sous_verrou()
	if erreur:
		st['backlog'] = vue_backlog(st, None, erreur)
		return
	b, maintenant, avant = r['backlog'], now_iso(), json.dumps(r['backlog'])
	needs = {n['id']: n for n in st['needs']}
	for f in b['fiches']:
		n = needs.get(f['besoin']) if f['etat'] == 'lancée' else None
		if n and n['status'] in ('done', 'dropped'):
			fait, ligne = n['status'] == 'done', f"besoin {n['id']} fait"
			if not fait:  # abandon : la preuve se revérifie, un travail déjà mergé ne se relance pas (issue 213)
				fait, manques = preuve_a_l_abandon(st, n)
				ligne = (f"besoin {n['id']} abandonné, preuve vraie ({n['doneWhen']})" if fait
				         else f"abandon de l'exécution (besoin {n['id']})" + (f" : {', '.join(manques)}" if manques else ''))
			backlog.noter(b, f['id'], ligne, maintenant, par='regisseur')
			f.update(etat='faite' if fait else 'prête', besoin=n['id'] if fait else None)
	fiches = {f['id']: f for f in b['fiches']}
	for n in st['needs']:  # besoin jetable d'une lentille : clos à sa proposition notée sur la fiche (issue 211)
		if n['kind'] == 'lentille' and n['status'] == 'open':
			journal = (fiches.get(n['ref'].split(':', 1)[1]) or {}).get('journal', [])
			prop = next((j['text'] for j in reversed(journal) if j['ts'] >= n['created'] and j['text'].lower().startswith('lentille')), None)
			if prop:
				close_need(st, n['id'], 'done', prop)
	etats = {f['id']: f['etat'] for f in b['fiches']}
	st['lot'] = [i for i in st['lot'] if etats.get(i) == 'prête']
	if st['lot']:
		lancer_fiches(st, r, list(st['lot']), 'Place libre')
	revue_tour(st, r, maintenant)
	st['backlog'] = vue_backlog(st, r)
	if json.dumps(b) != avant:
		ecrire_backlog(st, r)


def click_perm(nid, rep):
	"""Oui ou Non à la demande d'un agent bloqué. L'écran est relu (hors transaction) juste avant d'appuyer :
	si la demande a changé ou disparu, rien ne part ; une demande ne reçoit qu'une réponse."""
	n = find(load(), 'needs', nid)
	perm = n.get('perm')
	if n['status'] != 'open' or not n['agentBlocked'] or not perm or not perm['choix']:
		return 409, "Pas de demande à laquelle répondre d'ici : réponds dans le panneau de l'agent."
	panel, sig, oui = perm['panel'], perm_sig(perm), rep == 'oui'
	if n.get('permAnswered') == sig:
		return 409, 'Demande déjà répondue.'
	try:  # d'abord l'état de l'agent : une réponse illisible ne marque rien
		attend = agent_attend(panel)
	except Refus as err:
		return 409, str(err)
	if not attend:
		return 409, "L'agent n'attend plus de permission : rien n'est envoyé."
	with tx() as st:  # la réponse est marquée avant la frappe : un second clic, même pendant la frappe, est refusé
		n = find(st, 'needs', nid)
		if n['status'] != 'open' or not n.get('perm') or perm_sig(n['perm']) != sig or n.get('permAnswered') == sig:
			return 409, 'Demande déjà répondue ou changée.'
		n['permAnswered'] = sig
	try:  # tout ce qui suit est hors transaction, timeouts courts ; un refus ici libère la demande (rien n'est parti)
		ecran = lire_ecran(panel)
		vu = parse_ecran(ecran) if ecran is not None else None
		if not vu or not vu['choix'] or perm_sig(vu) != sig:
			raise Refus('La demande a changé ou disparu : recharge le suivi, relis, puis réponds.')
	except Refus as err:
		with tx() as st:
			n = find(st, 'needs', nid)
			if n.get('permAnswered') == sig:
				n['permAnswered'] = None
		return 409, str(err)
	detail = ' | '.join(x for x in (vu['commande'], vu['motif']) if x)
	reponse = f"{'Oui' if oui else 'Non'} à la demande {vu['genre']} : {detail}"
	verbe, *touches = SAISIES[vu['genre']][rep]
	try:
		cate('terminal', verbe, '--panel', panel, *touches, timeout=SCREEN_TIMEOUT)
	except (Refus, ValueError) as err:  # frappe peut-être partie (même sortie illisible) : la demande reste marquée
		with tx() as st:
			n = find(st, 'needs', nid)
			n['permNonConfirmee'] = True
			note(n, f'{reponse} (frappe non confirmée : {err})', 'clic')
		return 409, f'Frappe non confirmée ({err}) : vérifie dans le panneau de l\'agent.'
	with tx() as st:
		note(find(st, 'needs', nid), reponse, 'clic')
	return 303, '/'


def agent_attend(panel):
	"""L'agent de ce panneau est-il arrêté sur une permission (même test que tick) ? Hors transaction, timeout court."""
	try:
		agents = cate('agent', 'list', timeout=SCREEN_TIMEOUT)
		agents = agents if isinstance(agents, list) else agents.get('agents', [])
		a = next((a for a in agents if a.get('panelId') == panel), None)
		return bool(a) and bloque_sur_saisie(a)
	except (ValueError, KeyError, TypeError, AttributeError):  # JSON inattendu de cate
		raise Refus("État de l'agent illisible : rien n'est envoyé.")


# ---------- pages ----------

_md_cache = {}


def render_md(text):
	if text in _md_cache:
		return _md_cache[text]
	code, out, _ = RUN(['gh', 'api', 'markdown', '-f', f'text={text}', '-f', 'mode=gfm'])
	res = out if code == 0 and out.strip() else f'<pre>{html.escape(text)}</pre>'
	if code == 0:
		_md_cache[text] = res
	return res


def e(s):
	return html.escape(str(s)) if s is not None else ''


def layout(heading, body, refresh=False):
	meta = '<meta http-equiv="refresh" content="10">' if refresh else ''
	return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">{meta}
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(heading)}</title>
<link rel="stylesheet" href="{CSS}">
<style>
body{{background:#fff;margin:0;font:14px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#1f2328}}
main{{max-width:860px;margin:0 auto;padding:16px}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#59636e;margin-bottom:16px}}
section{{border:1px solid #d1d9e0;border-radius:6px;margin-bottom:16px}}
section>h2{{font-size:14px;margin:0;padding:8px 12px;background:#f6f8fa;border-bottom:1px solid #d1d9e0;border-radius:6px 6px 0 0}}
section.me>h2{{background:#fff8c5}}
ul{{list-style:none;margin:0;padding:0}} li{{padding:8px 12px;border-top:1px solid #eff2f5}} li:first-child{{border-top:0}}
.meta{{color:#59636e;font-size:12px}} .empty{{color:#59636e;padding:8px 12px}}
form{{display:inline}} .btn{{font:inherit;font-weight:600;border:1px solid #d1d9e0;border-radius:6px;padding:4px 12px;
background:#f6f8fa;cursor:pointer;margin-left:6px}} .btn.go{{background:#1f883d;color:#fff;border-color:#1a7f37}}
.btn.no{{color:#d1242f}} .card{{display:block;width:100%;text-align:left;margin:8px 0;padding:12px;border:1px solid #d1d9e0;
border-radius:6px;background:#fff;cursor:pointer;font:inherit}} .card.reco{{border-color:#1f883d;box-shadow:0 0 0 1px #1f883d}}
.card.no{{color:#d1242f;border-color:#d1242f}} .btn:disabled{{opacity:.5;cursor:not-allowed}}
.card b{{display:block}} .box{{border:1px solid #d1d9e0;border-radius:6px;padding:16px;margin:12px 0}}
textarea{{width:100%;box-sizing:border-box;font:inherit;padding:8px;border:1px solid #d1d9e0;border-radius:6px}}
a{{color:#0969da}}
</style></head><body><main>{body}</main></body></html>"""


def btn(path, label, cls='', h=None, **fields):
	extra = f'<input type="hidden" name="h" value="{e(h)}">' if h else ''
	extra += ''.join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())
	return (f'<form method="post" action="{e(path)}"><input type="hidden" name="token" value="{TOKEN}">{extra}'
	        f'<button class="btn {cls}">{e(label)}</button></form>')


def need_line(st, n):
	parts = [f"<b>{e(n['title'])}</b>"]
	meta = []
	if n['kind'] in ('pr', 'issue') and n['ref'] and gh_repo_cached(st):
		path = 'pull' if n['kind'] == 'pr' else 'issues'
		meta.append(f'<a href="https://github.com/{e(st["ghRepo"])}/{path}/{e(n["ref"])}">#{e(n["ref"])}</a>')
	if n['unblocks']:
		meta.append(f"débloque {e(n['unblocks'])}")
	if n['acceptance']:
		meta.append(f"acceptation : {e(n['acceptance'])}")
	if n.get('seen'):
		m, ef = n['seen']['model'], n['seen']['effort']
		meta.append(f"modèle {e(m)}" + (f", effort {e(ef)}" if ef else '') if m else 'modèle inconnu')
	j = jetons_besoin(n)  # jetons lus, jamais un 0 inventé : rien sans mesure
	if j is not None:
		meta.append(f'{jetons(j)} jetons')
	if n.get('seen') or n.get('costByPanel'):  # un agent est suivi : sa dépense, ou « coût inconnu » (tiret de Cate, usage illisible)
		c = cout_besoin(n)
		meta.append(f"coût {cout_texte(c, None in n['costByPanel'].values())}" if c is not None else 'coût inconnu')
	if n['status'] == 'open':  # jauge de contexte (spec 013, FR-001) : une par agent vivant, « contexte inconnu » sans mesure, jamais 0
		meta += ['contexte inconnu' if v is None else f'contexte {jetons(v)} jetons' for v in (n.get('contexte') or {}).values()]
	perm = n.get('perm') if n['agentBlocked'] else None  # états écrits avant ce champ : pas de demande lue
	if n['agentBlocked']:
		meta.append("agent bloqué sur une permission ou une question")
	if perm and perm['genre'] == 'hook' and not perm['commande']:
		meta.append("commande trop longue ou cadre illisible : pas de bouton")
	if perm and (perm['commande'] or perm['motif']):
		code = f"<code>{e(perm['commande'])}</code>" if perm['commande'] else ''
		meta.append('demande : ' + ' · '.join(x for x in (code, e(perm['motif'])) if x))
	if n['closeFailed']:
		meta.append("fermeture refusée (agent en plein tour ou travail non enregistré) : à fermer à la main")
	if n['status'] == 'open' and n.get('manques'):  # écrit par le tour : ce que la condition de fin attend encore
		meta.append('manque : ' + ', '.join(e(m) for m in n['manques']))
	if n['status'] == 'done' and 'tests-local' in (n['doneWhen'] or '').split(','):
		meta.append('tests déclarés, non revérifiés')
	if n['status'] == 'done' and n['evidence']:
		ev = n['evidence']
		meta.append(f'preuve : <a href="{e(ev)}">{e(ev)}</a>' if ev.startswith('http') else f'preuve : {e(ev)}')
	if n['kind'] == 'draft':
		meta += [f"modifié à {e(d['modifie'])}" for d in st['drafts'] if d['id'] == n['ref'] and d.get('modifie')]
		meta += [f"périmé : {e(d['perime'])}" for d in st['drafts'] if d['id'] == n['ref'] and d.get('perime')]
		meta += [f"envoi Slack incertain : vérifie le canal avant de renvoyer, puis « Envoyer quand même » sur {e(url(st, '/draft/' + d['id']))}"
		         for d in st['drafts'] if d['id'] == n['ref'] and d.get('incertain')]
	titles = [st['titles'].get(p) for p in n['panels'] if st['titles'].get(p)]
	if titles:
		meta.append('panneau : ' + ', '.join(e(t) for t in titles))
	actions = ''
	if n['status'] == 'open' and n['kind'] == 'draft':
		did = n['ref']
		actions = (btn(f'/draft/{did}/drop', 'Abandonner', 'no')
		           + f'<a class="btn go" href="/draft/{e(did)}">Lire et envoyer</a>')
	elif n['status'] == 'open' and n.get('worktree'):
		actions = btn(f"/wt/{n['id']}/keep", 'Garder') + btn(f"/wt/{n['id']}/remove", 'Supprimer', 'no')
	elif n['status'] == 'open' and n.get('orphan'):
		actions = btn(f"/orphan/{n['id']}/keep", 'Garder') + btn(f"/orphan/{n['id']}/close", 'Fermer', 'no')
	elif n['status'] == 'open' and n['kind'] == 'human' and (n['ref'] or '').startswith('q'):
		actions = f'<a class="btn go" href="/ask/{e(n["ref"])}">Répondre</a>'
		q = next((x for x in st['questions'] if x['id'] == n['ref']), None)
		locks = merge_locks(st, q) if q and q['action'] else []
		if q and q['action'] and not gh_frais(q):
			meta.append('état GitHub inconnu')
		if locks:
			meta.append('Merger grisé : ' + ' ; '.join(e(x) for x in locks))
			if merge_motif(q) == CONFLIT:
				actions = btn(f'/ask/{q["id"]}', 'Demander le rebase', 'go', choice='rebase') + actions
	if n['status'] == 'open' and perm and perm['choix'] and n.get('permAnswered') != perm_sig(perm):
		actions += btn(f"/perm/{n['id']}/non", 'Non', 'no') + btn(f"/perm/{n['id']}/oui", 'Oui', 'go')
	elif n['status'] == 'open' and n['agentBlocked'] and n.get('blockedPanel'):  # sans bouton prouvé : le panneau en texte
		if perm and n.get('permNonConfirmee') and n.get('permAnswered') == perm_sig(perm):
			meta.append('réponse envoyée, non confirmée')
		meta.append(f"à traiter dans le panneau « {e(st['titles'].get(n['blockedPanel']) or n['blockedPanel'])} »")
	lue = n['agentBlocked'] and n.get('blockedPanel') or n['closeFailed']  # déjà dite ci-dessus : panneau à ouvrir, fermeture à la main
	if n['status'] == 'open' and attend(n) and not actions and not lue:  # aucun bouton : dire comment elle se ferme
		meta.append(f"se ferme sur {e(n['doneWhen'])}" if fin_lisible(n) else f"se ferme par agence need done {e(n['id'])} --evidence ...")
	head = f'<div style="display:flex;justify-content:space-between;gap:8px"><span>{" ".join(parts)}</span><span>{actions}</span></div>'
	return f'<li>{head}<div class="meta">{" · ".join(meta)}</div></li>'


def gh_repo_cached(st):
	return st.get('ghRepo')


def section(st, name, needs, cls=''):
	items = ''.join(need_line(st, n) for n in needs) or '<div class="empty">Rien.</div>'
	return f'<section class="{cls}"><h2>{e(name)} ({len(needs)})</h2><ul>{items}</ul></section>'


def page_suivi(st):
	opened = [n for n in st['needs'] if n['status'] == 'open']
	mine = [n for n in opened if n['owner'] == OWNER_HUMAIN]
	block = [n for n in opened if n['owner'] != OWNER_HUMAIN and attend(n)]
	rest = [n for n in opened if n not in mine and n not in block]
	done = sorted([n for n in st['needs'] if n['status'] == 'done'], key=lambda n: n['updated'], reverse=True)[:20]
	total, partiel = cout_projet(st)
	body = (f"<h1>{e(st['repo'])}</h1><div class=\"sub\">Agents : {st['agentsActive']} en cours, {st['agentsWaiting']} en attente (plafond {plafond(st)}) · "
	        f"dépense des agents : {cout_texte(total, partiel) if total is not None else 'coût inconnu'} · "
	        f"mis à jour {time.strftime('%H:%M:%S')}</div>"
	        + section(st, 'À toi', block + mine, 'me')
	        + section(st, 'Fait', done) + section(st, 'Reste à faire', rest))
	return layout(f"Suivi : {st['repo']}", body, refresh=True)


def page_draft(st, did):
	d = find(st, 'drafts', did)
	with open(draft_path(did)) as f:
		texte = f.read()
	kind = d['cible'].split(':', 1)[0]
	label = {'issue': 'Issue', 'pr': 'Pull request', 'comment': 'Commentaire', 'slack': 'Message Slack', 'mail': 'Mail',
	         'outil': 'Écriture'}[kind]
	montre = render_md(texte)  # le bouton Envoyer porte l'empreinte du texte du fichier, jamais celle de l'affichage
	if kind == 'outil':  # spec 012 (FR-004) : l'outil par le nom du connecteur, les arguments lisibles
		label = 'Écriture dans ' + nom_connecteur(d['cible'])
		with contextlib.suppress(ValueError):
			montre = f'<pre>{e(json.dumps(json.loads(texte), ensure_ascii=False, indent=1))}</pre>'
	actions = ''
	if d['statut'] == 'à valider':
		actions = (btn(f'/draft/{did}/edit', 'Modifier') + btn(f'/draft/{did}/drop', 'Abandonner', 'no')
		           + (btn(f'/draft/{did}/send', 'Envoyer quand même (canal vérifié)', 'no', h=sha(texte.strip()), confirme='1')
		              if d.get('incertain') else btn(f'/draft/{did}/send', 'Envoyer', 'go', h=sha(texte.strip()))))
		if d.get('incertain'):
			actions = '<p class="meta"><b>Envoi incertain : vérifie le canal avant de renvoyer.</b></p>' + actions
	link_html = f' · <a href="{e(d["url"])}">{e(d["url"])}</a>' if d['url'] else ''
	body = (f'<div class="sub"><a href="/">Suivi</a> · {label} · {e(d["cible"])} · {e(d["statut"])}{link_html}</div>'
	        f'<h1>{e(d["titre"] or "")}</h1><div class="box markdown-body">{montre}</div>'
	        f'<div style="text-align:right">{actions}</div>'
	        '<p class="meta">Modifier ouvre le texte dans un éditeur ; enregistrer puis recharger cette page. '
	        'Seul le bouton Envoyer fait partir ce texte.</p>')
	return layout(f'Brouillon {did}', body)


def nom_connecteur(cible):
	"""« Outil factice (ecrire) » pour outil:factice:ecrire ; l'id brut si le catalogue est illisible."""
	import metiers
	_, ident, outil = cible.split(':', 2)
	with contextlib.suppress(metiers.Invalide):
		c = metiers.connecteur(metiers.charger(), ident)
		if c:
			return f"{c['nom']} ({outil})"
	return f'{ident} ({outil})'


def page_ask(st, qid):
	q = find(st, 'questions', qid)
	if q['answer'] is not None:
		cards = f'<p>Répondu : <b>{e(q["answer"])}</b></p>'
	else:
		locks = merge_locks(st, q) if q['action'] else []
		inconnu = '<p class="meta">état GitHub inconnu</p>' if q['action'] and not gh_frais(q) else ''
		FORCE = '<input type="hidden" name="force" value="1">'

		faites = [c is None for c in q.get('clics') or [''] * len(q['options'])]  # option déjà faite : son clic vaut None (issue 202)
		premiere = faites.index(False) if False in faites else None  # la recommandée : la première encore possible

		def card(i, o):
			if faites[i]:
				return f'<button class="card" disabled><b>{e(o["label"])} : déjà fait</b><span class="meta">{e(o["detail"])}</span></button>'
			# Merger verrouillé : le bouton « quand même » prend la place de l'option, mêmes dimensions, verrous au-dessus.
			force = i == 0 and locks
			confirm = ' onsubmit="return confirm(' + e(json.dumps('Merger quand même, malgré :\n' + '\n'.join(f'- {x}' for x in locks), ensure_ascii=False)) + ')"'
			reco = '' if force else ' reco' if i == premiere else ''
			label = f"Merger quand même ({valeurs(st)['livraison.methode']})" if force else o['label'] + (' (Recommandé)' if i == premiere else '')
			return ((('<p class="meta">Merger grisé :</p><ul>' + ''.join(f'<li>{e(x)}</li>' for x in locks) + '</ul>') if force else '')
			        + f'<form method="post" action="/ask/{qid}" style="display:block"{confirm if force else ""}><input type="hidden" name="token" value="{TOKEN}">'
			        f'<input type="hidden" name="choice" value="{i}">{FORCE if force else ""}'
			        f'<button class="card{" no" if force else reco}"><b>{e(label)}</b><span class="meta">{e(o["detail"])}</span></button></form>')
		cards = inconnu + ''.join(card(i, o) for i, o in enumerate(q['options']))
		if locks and merge_motif(q) == CONFLIT:
			cards += btn(f'/ask/{qid}', 'Demander le rebase', 'go', choice='rebase')
		cards += (f'<form method="post" action="/ask/{qid}" style="display:block"><input type="hidden" name="token" value="{TOKEN}">'
		          '<textarea name="libre" rows="3" placeholder="Autre réponse"></textarea>'
		          '<div style="text-align:right"><button class="btn">Répondre</button></div></form>'
		          # Actif sans JavaScript (le serveur refuse le vide) ; le script le grise tant que le champ est vide,
		          # au chargement et au retour arrière (pageshow), où le navigateur restaure le texte sans événement input.
		          '<script>(function(){var f=document.currentScript.previousElementSibling,t=f.querySelector("textarea"),b=f.querySelector("button");'
		          'function s(){b.disabled=!t.value.trim()}t.oninput=s;addEventListener("pageshow",s);s()})()</script>')
	body = (f'<div class="sub"><a href="/">Suivi</a> · question de {e(st["titles"].get(q["agent"], q["agent"]))}</div>'
	        f'<h1>{e(q["question"])}</h1>{cards}')
	return layout('Question', body)


def page_erreur(path, msg):
	back = f'<a href="{e(path)}">Retour à la question</a> · ' if re.match(r'^/ask/q\d+$', path) else ''
	return layout('Action', f'<p>{e(msg)}</p><p>{back}<a href="/">Suivi</a></p>')


class Pages(http.server.BaseHTTPRequestHandler):
	def send(self, code, body, location=None, ctype='text/html'):
		data = body.encode()
		try:  # le navigateur a pu fermer avant la réponse : l'action est déjà faite, seule la réponse ne part plus
			self.send_response(code)
			if location:
				self.send_header('Location', location)
			self.send_header('Content-Type', f'{ctype}; charset=utf-8')
			self.send_header('Content-Length', str(len(data)))
			self.end_headers()
			self.wfile.write(data)
		except (BrokenPipeError, ConnectionResetError):
			log(f'client parti avant la réponse : {self.command} {self.path}')

	def do_GET(self):
		if not PAGES:
			return self.send(404, 'Introuvable', ctype='text/plain')
		st = load()
		path = urllib.parse.urlparse(self.path).path
		try:
			if path == '/':
				return self.send(200, page_suivi(st))
			m = re.match(r'^/draft/(d\d+)$', path)
			if m:
				return self.send(200, page_draft(st, m.group(1)))
			m = re.match(r'^/ask/(q\d+)$', path)
			if m:
				return self.send(200, page_ask(st, m.group(1)))
		except (Refus, FileNotFoundError) as err:
			return self.send(404, layout('Introuvable', f'<p>{e(err)}</p><p><a href="/">Suivi</a></p>'))
		self.send(404, layout('Introuvable', '<p><a href="/">Suivi</a></p>'))

	def do_POST(self):
		size = int(self.headers.get('Content-Length') or 0)
		form = urllib.parse.parse_qs(self.rfile.read(size).decode())
		as_json = 'application/json' in (self.headers.get('Accept') or '')  # panneau agence de Cate : pas de page
		if not token_ok(form):
			if as_json:
				return self.send(403, json.dumps({'code': 403, 'message': 'Jeton invalide'}), ctype='application/json')
			return self.send(403, layout('Refusé', '<p>Jeton invalide : recharge la page.</p>'))
		try:
			code, msg = click(urllib.parse.urlparse(self.path).path, form)
		except Refus as err:
			code, msg = 409, str(err)
		if as_json:
			return self.send(200 if code == 303 else code, json.dumps({'code': code, 'message': msg}, ensure_ascii=False),
			                 ctype='application/json')
		if code == 303:
			return self.send(303, '', msg)
		self.send(code, page_erreur(urllib.parse.urlparse(self.path).path, msg))

	def log_message(self, fmt, *args):
		pass


# ---------- régisseur ----------

def gh_needed(st):
	nums = set()
	for n in st['needs']:
		if n['status'] != 'open':
			continue
		if n['kind'] in ('pr', 'issue') and (n['ref'] or '').isdigit():
			nums.add(n['ref'])
		nums |= nums_fin(n)
	return sorted(nums, key=int)


def gh_states(st, nums):
	repo = gh_repo(st)
	if not nums or not repo:
		return {}
	owner, name = repo.split('/')
	rollup = 'commits(last:1){nodes{commit{statusCheckRollup{state}}}}'  # ci-green : même appel, aucun gh de plus
	fields = ' '.join(f'n{x}: issueOrPullRequest(number:{x}){{__typename ... on PullRequest{{state url {rollup}}} ... on Issue{{state url}}}}'
	                  for x in nums)
	query = f'query{{repository(owner:"{owner}",name:"{name}"){{{fields}}}}}'
	code, out, err = RUN(['gh', 'api', 'graphql', '-f', f'query={query}'], timeout=GH_TIMEOUT)
	if code != 0:
		log(f'gh graphql : {err.strip()}')
		return {}
	data = (json.loads(out).get('data') or {}).get('repository') or {}
	return {k[1:]: {'repo': repo, 'type': v.get('__typename'), 'state': v.get('state'), 'url': v.get('url'), 'checks': etat_checks(v)} for k, v in data.items() if v}


def etat_checks(noeud):
	"""État du statusCheckRollup du dernier commit d'une PR (SUCCESS, FAILURE, PENDING...), None s'il n'y en a pas."""
	with contextlib.suppress(KeyError, IndexError, TypeError, AttributeError):
		return noeud['commits']['nodes'][-1]['commit']['statusCheckRollup']['state']
	return None


# ---------- demandes de permission d'un agent bloqué ----------

BORDURES = '─│┃╭╮╰╯ '
SEP_RE = re.compile(r'^╌+$')
HOOK_RE = re.compile(r'^Hook \S+ requires confirmation')
BOUTONS_RE = re.compile(r'^\[\s*Cancel\s*\]\s*\[\s*Proceed\s*\]')
CASE_RE = re.compile(r'^\d+\.\s*\[[ xX✔]?\]')
PIED = 6  # lignes utiles tolérées sous une demande (pied de page, barre d'état) ; au-delà elle est dans l'historique, périmée
SCREEN_TIMEOUT = 5  # secondes : un terminal qui ne répond pas ne tient ni le régisseur ni un clic
# Réponse à un menu « 1. Yes / 2. No » dont le curseur est sur 1 (relevé le 17/11 sur les écrans réels).
# Oui : Entrée, vérifié à la main sur « Switch model? ». Non : Échap, annoncé à l'écran (« Esc to cancel »), non éprouvé.
# Seuls hook et modèle ont des boutons : blast-radius (hotkeys y et c dans son panneau, pas prouvés depuis un terminal) et
# les questions à cases restent en affichage seul.
SAISIES = {g: {'oui': ('press', 'enter'), 'non': ('press', 'escape')} for g in ('hook', 'modele')}


def parse_ecran(text):
	"""Demande affichée au bas d'un écran de terminal : {genre, commande, motif, choix} ou None.
	genre : hook (confirmation d'un hook), modele (Switch model?), blast (blast-radius) et question (cases à cocher),
	ces deux derniers sans bouton. choix : ['oui', 'non'] si l'humain peut répondre d'un bouton (menu dont le curseur
	est sur « 1. »), [] sinon."""
	pairs = []  # (ligne préfixée par « │ », curseur ❯, texte) ; les lignes vides ou faites de bordures sont écartées
	for l in text.splitlines():
		s = l.strip()
		barre = s.startswith('│')  # le contenu d'un cadre porte la barre ; les séparateurs du cadre n'en portent pas
		s = s.lstrip('│').strip()
		row = ' '.join(s.lstrip('❯').split())
		if row.strip(BORDURES):
			pairs.append((barre, s.startswith('❯'), row))
	bar, cur, rows = [p[0] for p in pairs], [p[1] for p in pairs], [p[2] for p in pairs]

	def last(pred):
		return next((i for i in range(len(rows) - 1, -1, -1) if pred(rows[i])), None)

	def menu(i):  # « 1. Yes… » puis « 2. No… » à partir de rows[i] : index de « 2. No », sinon None
		return i + 1 if i + 1 < len(rows) and rows[i].startswith('1. Yes') and rows[i + 1].startswith('2. No') else None

	oui_non = lambda i: ['oui', 'non'] if cur[i] else []  # Entrée valide la ligne sous le curseur : sur 2, elle dirait Non
	found = []
	i = last(HOOK_RE.match)
	j = None if i is None else next((k for k in range(i + 1, len(rows)) if rows[k].startswith('Do you want to proceed')), None)
	if j is not None and j + 1 < len(rows) and menu(j + 1):
		# Le cadre : « Bash command », description, pointillés, commande, pointillés, « Hook ... ». Seuls des pointillés SANS
		# barre sont des séparateurs : une ligne « │ ╌╌╌ » est du contenu de la commande. Cadre incomplet (haut hors de
		# l'écran lu, en-tête ou séparateur absent, commande vide ou ligne sans barre) : commande '' et pas de bouton.
		sep = lambda k: bool(SEP_RE.match(rows[k])) and not bar[k]
		s2, cmd = i - 1, ''
		if s2 >= 0 and sep(s2):
			entete = lambda k: rows[k] == 'Bash command' and not bar[k]
			h = next((k for k in range(s2 - 1, -1, -1) if entete(k)), None)
			seps = [] if h is None else [k for k in range(h + 1, s2) if sep(k)]  # un seul séparateur entre l'en-tête et le bas
			if len(seps) == 1 and not (h and entete(h - 1)) and seps[0] + 1 < s2 and all(bar[seps[0] + 1:s2]):
				cmd = ' '.join(rows[seps[0] + 1:s2])
		motif = ' '.join(r for r in rows[i + 1:j] if not r.endswith('to update hooks'))
		found.append((j + 2, {'genre': 'hook', 'commande': cmd, 'motif': re.sub(r'\s*\[settings\]', '', motif),
		                      'choix': oui_non(j + 1) if cmd else []}))
	i = last(lambda r: r.startswith('Switch model?'))
	y = None if i is None else next((k for k in range(i + 1, min(i + 6, len(rows))) if menu(k)), None)
	if y is not None:
		found.append((y + 1, {'genre': 'modele', 'commande': re.sub(r'^1\.\s*Yes,?\s*', '', rows[y]),
		                      'motif': ' '.join(rows[i:i + 2]), 'choix': oui_non(y)}))
	i = last(BOUTONS_RE.match)
	if i:
		above = rows[max(0, i - 2):i]
		found.append((i, {'genre': 'blast', 'commande': above[-1], 'motif': above[0] if len(above) == 2 else '', 'choix': []}))
	i = last(CASE_RE.match)
	if i is not None and 'Submit' in rows[i + 1:]:
		found.append((i + 1 + rows[i + 1:].index('Submit'), {'genre': 'question', 'commande': '', 'motif': '', 'choix': []}))
	if not found:
		return None
	end, perm = max(found, key=lambda f: f[0])
	return perm if len(rows) - 1 - end <= PIED else None


def perm_sig(perm):
	"""Empreinte d'une demande (le compte à rebours de blast-radius n'en fait pas partie)."""
	return sha('\x1f'.join((perm['genre'], perm['commande'], perm['motif'])))[:16]


def lire_ecran(panel):
	"""Bas de l'écran d'un terminal, ou None si la lecture échoue. Toujours hors transaction."""
	code, out, _ = RUN(['cate', 'terminal', 'read', '--panel', panel, '--lines', '200'], timeout=SCREEN_TIMEOUT)  # 40 perdait le haut du cadre d'une longue commande
	return out if code == 0 else None


def ecrans_a_lire(snap, agents):
	"""Panneaux d'agents bloqués (même test que tick) portés par un besoin ouvert."""
	ouverts = {p for n in snap['needs'] if n['status'] == 'open' for p in n['panels']}
	return [a['panelId'] for a in agents
	        if a['panelId'] in ouverts and bloque_sur_saisie(a)]


def set_perm(n, panel, text):
	"""Demande lue à l'écran du panneau bloqué. Lecture échouée (None) : on garde ce qu'on savait."""
	if text is None:
		return
	perm = parse_ecran(text)
	n['perm'] = dict(perm, panel=panel) if perm else None
	if n.get('permAnswered') and (not perm or perm_sig(perm) != n['permAnswered']):
		n['permAnswered'] = n['permNonConfirmee'] = None


def orphelins(st, rows, agents):
	"""Terminaux sans agent que l'humain voudra peut-être fermer : {panneau: titre}. Un seul critère (décision n271) :
	terminal titré « #n<chiffres> » sans agent vivant (ni running ni waitingForInput). Jamais : panneau du projet ou
	d'un besoin ouvert, gardé, terminal qui appelle."""
	vivants = {a['panelId'] for a in agents if a.get('state') in ('running', 'waitingForInput')}
	return {p: r['title'] for p, r in rows.items()
	        if r.get('type') == 'terminal' and re.match(r'^#n\d+ ', r.get('title') or '') and p not in vivants
	        and not r.get('caller') and p not in st['orphanGardes'] and not protege(st, p, None)}


def tick(st, live, agents, gh, now, screens=None, panneaux=None, usage=None, mesures=None):
	"""Un tour du régisseur : met l'état à jour, rend les effets ('close', panneau, besoin) et ('notify', panneau, texte).
	screens : écran lu de chaque agent bloqué ({panneau: texte}), pour afficher sa demande.
	panneaux : lignes de cate panel list par id ; sans elles, pas de balayage des orphelins.
	mesures : lignes de cate agent usage par panneau (jetons), déjà lues ; None si illisibles."""
	import backlog  # voir registres()
	screens = screens or {}
	orch = st['panels'].get('orchestrator')
	effects = []
	notified = set(st['notified'])

	def once(key, panel, msg):
		if key not in notified:
			notified.add(key)
			effects.append(('notify', panel, msg))

	for n in st['needs']:  # fermeture voulue (apply) mais interrompue avant ses effets : on la reprend, idempotent
		if n['status'] == 'done' and n.get('closing'):
			todo = [p for p in n['panels'] if p in live and p != n.get('closeSkip') and not protege(st, p, n['id'])]
			if todo and not n['closeFailed']:
				effects += [('close', p, n['id']) for p in todo]
			elif not todo:
				n['closing'] = False  # plus rien d'éligible : la fermeture voulue est finie

	by_panel = {a['panelId']: a for a in agents}
	for n in st['needs']:
		if n['status'] != 'open':
			continue
		ref_state = gh.get(n['ref'] or '') if n['kind'] in ('pr', 'issue') else None
		fait, n['manques'] = fin(n, gh)
		done_by = None
		if ref_state and n['kind'] == 'pr' and ref_state['state'] == 'CLOSED':
			close_need(st, n['id'], 'dropped')
			effects += [('close', p, n['id']) for p in n['panels'] if p in live]
			effects.append(('notify', orch, f"PR #{n['ref']} fermée sans merge : {n['title']} abandonné."))
			evenement(st, 'abandon', 'un second besoin est abandonné (PR fermée sans merge) en 24 h : revoir la relecture ou la livraison ?')
			continue
		if ref_state and ref_state['state'] in ('MERGED', 'CLOSED'):
			done_by = ref_state
		elif fait:
			nums = sorted(nums_fin(n), key=int)  # fait sans --evidence : au moins une condition machine, donc un numéro lu
			done_by = next((gh[x] for x in nums if gh[x].get('url')), gh[nums[0]])
		if done_by:
			close_need(st, n['id'], 'done', done_by.get('url') or done_by['state'])
			effects += [('close', p, n['id']) for p in n['panels'] if p in live]
			if n['owner'] == OWNER_HUMAIN:
				effects.append(('notify', orch, f"Fait par {nom()} : {n['title']} ({done_by['state']})."))
			continue
		in_flight = n['kind'] == 'draft' and any(d['id'] == n['ref'] and (d['statut'] == 'envoyer' or d.get('incertain')) for d in st['drafts'])
		if n['panels'] and not any(p in live for p in n['panels']) and not in_flight:
			close_need(st, n['id'], 'dropped')
			for q in st['questions']:  # sa carte n'a plus de besoin : jamais ouverte sans fin
				if q['needId'] == n['id'] and q['answer'] is None:
					q['answer'] = 'panneau fermé'
			if n['kind'] == 'draft':
				with contextlib.suppress(Refus):
					d = find(st, 'drafts', n['ref'])
					if d['statut'] == 'à valider':
						d['statut'] = 'abandonné'
			continue
		blocked, seen = [], False  # panneaux d'agents bloqués du besoin : un seul libre ne le débloque pas
		for p in n['panels']:
			a = by_panel.get(p)
			if not a:
				continue
			seen = True
			if bloque_sur_saisie(a):
				blocked.append(p)
				once(f"blocked:{p}:{n['id']}", orch, f"Agent {a.get('title') or p} bloqué (permission ou question) sur {n['id']}.")
			rapportes = rapportes_de(n)
			etat = rapportes.get(p)
			if etat:  # rapporté : au repos d'abord, puis relancé (running) : son prochain « fini » réveille de nouveau
				if a['state'] in ('running', 'waitingForInput'):
					if etat == 'repos':
						del rapportes[p]
				else:
					rapportes[p] = 'repos'
			if a['state'] == 'finished' and not a_rapporte(st, n, p):
				once(f"finished:{p}", orch, f"Agent {a.get('title') or p} a fini ({n['id']}) : lis son rapport, puis agence need done {n['id']} --evidence ...")
		if seen:
			n['agentBlocked'] = bool(blocked)
			if blocked:
				lus = [(p, screens[p]) for p in blocked if screens.get(p) is not None]
				p, texte = next((x for x in lus if parse_ecran(x[1])), lus[0] if lus else (blocked[0], None))  # la première demande trouvée
				n['blockedPanel'] = p
				set_perm(n, p, texte)
			else:
				n['perm'] = n['permAnswered'] = n['permNonConfirmee'] = None
		agent = next((by_panel[p] for p in n['panels'] if p in by_panel), None)
		if agent:  # lus dans cate agent list ; absents tant que l'app n'a pas le build qui les rend
			n['seen'] = {'model': agent.get('model'), 'effort': agent.get('effort')}
		for p in n['panels']:  # dernier coût lu par panneau : un panneau fermé ne le fait pas retomber
			c = (usage or {}).get(p)
			if cout_valide(c):
				n.setdefault('costByPanel', {})[p] = c
			elif p in (usage or {}):  # agent connu de Cate sans coût lisible (tiret, négatif, NaN) : inconnu, sans effacer un coût déjà lu
				n.setdefault('costByPanel', {}).setdefault(p, None)
		ctx = {p: contexte(mesures, p) for p in n['panels'] if p in by_panel}  # jauge (spec 013) : agents vivants du tour seulement
		if ctx:
			n['contexte'] = ctx
		else:
			n.pop('contexte', None)
		for p in n['panels']:  # dernier relevé de jetons par panneau, comme le coût ; illisible : rien posé
			j = backlog.consomme(mesures, [p])
			if j is not None:
				n.setdefault('jetonsParPanneau', {})[p] = j
	if panneaux is not None:  # un orphelin n'est proposé qu'au 2e tour ; l'offre se clôt si le panneau meurt ou n'en est plus un
		candidats = orphelins(st, panneaux, agents)
		st['orphanVus'] = {p: st['orphanVus'].get(p, 0) + 1 for p in candidats}
		st['orphanGardes'] = [p for p in st['orphanGardes'] if p in panneaux]
		for n in st['needs']:
			if n['status'] == 'open' and n.get('orphan') and n['orphan']['panel'] not in candidats:
				close_need(st, n['id'], 'dropped')
		for p, titre in candidats.items():
			if st['orphanVus'][p] >= 2:
				n, neuf = add_need(st, 'human', f'Fermer le panneau « {titre} » (sans agent) ?', ref=f'orphan:{p}', owner=OWNER_HUMAIN)
				if neuf:
					n['orphan'] = {'panel': p, 'title': titre}
	reglages = valeurs(st)  # notifications.* (spec 008), relues à chaque tour
	for n in st['needs']:  # une notification par ligne qui attend, un rappel, puis rien
		if not attend(n):
			n.pop('notifTs', None)  # la ligne repart de zéro si elle attend de nouveau
			n.pop('notifRappel', None)
		elif reglages['notifications.systeme'] == 'oui':
			if 'notifTs' not in n:
				n['notifTs'], prefixe = now, ''
			elif reglages['notifications.rappel'] and not n.get('notifRappel') and now - n['notifTs'] >= reglages['notifications.rappel']:
				n['notifRappel'], prefixe = True, 'Rappel : '
			else:
				continue
			effects.append(('toast', n['id'], (st['repo'], f"{prefixe}{n['id']} {n['title']} : {action_attendue(st, n)}")))
	mine = [a for a in agents if a['panelId'] not in (orch, st['panels'].get('regisseur'))]  # l'interlocuteur prend une place (spec 010, plan.md:64)
	active = len([a for a in mine if a.get('state') == 'running'])
	waiting = len([a for a in mine if a.get('state') == 'waitingForInput'])
	vivants = active + waiting
	if st['agentsActive'] + st['agentsWaiting'] >= plafond(st) > vivants:
		effects.append(('notify', orch, f'Une place est libre : {vivants} en cours sur {plafond(st)}.'))
	elif vivants >= plafond(st) > st['agentsActive'] + st['agentsWaiting']:  # le plafond vient d'être atteint (spec 015, FR-020)
		evenement(st, 'plafond', f"le plafond d'agents ({plafond(st)}) est atteint pour la deuxième fois en 24 h : à relever ?")
	st['agentsActive'] = active
	st['agentsWaiting'] = waiting
	st['notified'] = sorted(notified)
	return effects


def apply(st, effects):
	"""File les effets ('close', panneau, besoin) et ('notify', panneau, texte) ; tx() les joue après son verrou.
	La fermeture voulue est écrite avec l'état (need['closing']) : un arrêt avant les effets est repris par tick()."""
	for kind, _, arg in effects:
		if kind == 'close':
			with contextlib.suppress(Refus):
				find(st, 'needs', arg)['closing'] = True
	st.setdefault('_after', []).extend(effects)


def agents_by_panel():
	with contextlib.suppress(Refus):
		rows = cate('agent', 'list')
		return {a['panelId']: a for a in (rows if isinstance(rows, list) else rows.get('agents', []))}
	return {}


def protege(st, panel, nid):
	"""Panneau du projet (orchestrateur, régisseur, suivi) ou rattaché à un autre besoin ouvert : jamais forcé."""
	return panel in st['panels'].values() or any(
		n['id'] != nid and n['status'] == 'open' and panel in n['panels'] for n in st['needs'])


def forcable(snap, panel, nid):
	"""--discard seulement pour un panneau lancé pour CE besoin par l'orchestrateur (état, pas titre) et clos avec preuve.
	Un panneau rattaché par un autre appelant, ou dans un état écrit avant ce champ, n'est jamais forcé."""
	need = next((n for n in snap['needs'] if n['id'] == nid), None)
	if not need or need['status'] != 'done' or protege(snap, panel, nid) or panel not in need.get('launched', []):
		return False
	a = agents_by_panel().get(panel)  # état de CET agent à l'instant, pas celui du début du lot
	return bool(a and a.get('state') == 'waitingForInput' and a.get('canReceivePrompt', True))


# ---------- rapports de fin (#n34) ----------
# `agence report` n'écrit que l'état. Le tour du régisseur lit git hors transaction (verifier_rapport), décide sur ces faits
# (rapports_tour, sous le verrou) et joue les gestes après (run_after) : aucun jeton tant que le rapport est conforme.

SHA_RE = re.compile(r'[0-9a-f]{7,40}')


def cmd_report(a):
	require_cate()
	if a.statut not in ('ok', 'bloque', 'ecart'):
		raise Refus('--statut : ok, bloque ou ecart')
	if a.pousse not in ('oui', 'non'):
		raise Refus('--pousse : oui ou non')
	if not SHA_RE.fullmatch(a.sha):
		raise Refus('--sha : le HEAD commité du worktree (7 à 40 caractères hexadécimaux)')
	if not a.preuve.strip():
		raise Refus('--preuve : la commande et son résultat')
	code, top, _ = RUN(['git', 'rev-parse', '--show-toplevel'])
	me = caller_panel()
	with tx() as st:
		if not st['port']:
			raise Refus("régisseur non démarré : l'orchestrateur lance d'abord « agence boot » ; sinon, rapport en texte libre par cate agent send")
		n = find(st, 'needs', a.id)
		if n['status'] != 'open':
			raise Refus(f"{a.id} est {n['status']} : rien à rapporter")
		rid = new_id(st, 'r')
		st['rapports'].append({
			'id': rid, 'need': a.id, 'panel': me, 'cwd': top.strip() if code == 0 else None, 'statut': a.statut, 'sha': a.sha,
			'pousse': a.pousse, 'preuve': ' '.join(a.preuve.split())[:2000], 'nonVerifie': (a.non_verifie or '').strip() or None,
			'fichiers': [f.strip() for f in (a.fichiers or '').split(',') if f.strip()], 'ts': now_iso()})
	print(rid)


def verifier_rapport(st, r):
	"""Écarts d'un rapport (liste vide : conforme). Lit git dans le worktree du rapporteur, hors transaction.
	Le SHA doit être le HEAD du worktree ; poussé : il est sur origin/<branche du worktree> (la référence locale, mise à jour
	par le push) ; le worktree est propre. Le répertoire doit être un worktree du besoin ou la racine (poste sans worktree)."""
	cwd = r.get('cwd')
	sains = {os.path.realpath(p) for p, _ in worktrees_du_besoin(r['need'])} | {os.path.realpath(root())}
	if not cwd or os.path.realpath(cwd) not in sains:
		return [f'répertoire hors des worktrees du besoin ({cwd})']

	def git(*args):
		return RUN(['git', '-C', cwd, *args])

	code, plein, _ = git('rev-parse', '--verify', r['sha'] + '^{commit}')
	if code != 0 or not plein.strip():
		return [f"SHA inconnu dans {os.path.basename(cwd)} : {r['sha'][:12]}"]
	plein = plein.strip()
	ecarts = []
	tete = git('rev-parse', 'HEAD')[1].strip()
	if tete != plein:
		ecarts.append(f'SHA {plein[:7]} différent du HEAD du worktree ({tete[:7]})')
	if r['pousse'] == 'oui':
		branche = git('rev-parse', '--abbrev-ref', 'HEAD')[1].strip()
		if branche in ('', 'HEAD'):
			ecarts.append('non poussé : worktree sans branche')
		elif git('merge-base', '--is-ancestor', plein, f'origin/{branche}')[0] != 0:
			ecarts.append(f'non poussé : {plein[:7]} absent de origin/{branche}')
	code, sale, _ = git('status', '--porcelain')
	if code != 0 or sale.strip():
		ecarts.append('worktree sale' if code == 0 else 'git status illisible')
	return ecarts


def orga_lue():
	"""L'orga du workspace, ou None si elle est invalide ou illisible : rien ne se lance alors (skill, étape 4)."""
	try:
		r = org_lire()
	except (Env, Refus) as err:
		log(f'orga illisible : {err}')
		return None
	return r if r.get('ok') else None


def rapportes_de(n):
	"""Panneaux ayant rapporté sur ce besoin : panneau -> attente | repos (l'état du premier commit les gardait en liste)."""
	n['rapportes'] = dict.fromkeys(n['rapportes'], 'attente') if isinstance(n.get('rapportes'), list) else n.get('rapportes', {})
	return n['rapportes']


def a_rapporte(st, n, panel):
	"""Le panneau a un rapport en attente ou traité sur ce besoin : son « fini » ne réveille pas l'orchestrateur."""
	return panel in rapportes_de(n) or any(r['panel'] == panel and r['need'] == n['id'] for r in st['rapports'])


def role_du_titre(st, nid, panel):
	"""Rôle du titre « #<besoin> <rôle> » d'un panneau (convention du skill), ou None."""
	m = re.match(rf'#{re.escape(nid)} (\S+)', (st['titles'] or {}).get(panel) or '')
	return m and m.group(1)


def role_du_rapport(st, r, roles):
	"""Poste du rapporteur : suffixe de son worktree « <besoin>-<rôle> », sinon le rôle de son titre ; None hors orga."""
	suffixe = os.path.basename(r.get('cwd') or '').removeprefix(r['need'] + '-')
	return next((c for c in (suffixe, role_du_titre(st, r['need'], r['panel'])) if c in roles), None)


def rapports_tour(st, ecarts, orga, agents=()):
	"""Tour du régisseur, sous le verrou : chaque rapport vérifié (ecarts : id -> motifs) sort de la file.
	Écart ou statut bloque, ecart : une ligne au journal et un message court à l'orchestrateur. Conforme : une ligne au journal,
	le panneau rattaché, puis les liens de l'orga (orga None : illisible) : poste suivant lancé une fois (marqueur `postes`),
	relation verify. L'orchestrateur n'est prévenu que d'un lien qui attend un clic ou un plafond, ou, une seule fois par besoin,
	quand plus rien ne suit : « prêt à clore »."""
	orch, effets = st['panels'].get('orchestrator'), []
	for r in list(st['rapports']):
		if r['id'] not in ecarts:
			continue  # écrit pendant la lecture de git : au tour suivant
		st['rapports'].remove(r)
		n = next((x for x in st['needs'] if x['id'] == r['need'] and x['status'] == 'open'), None)
		if n is None:
			continue
		nid, motifs = n['id'], ecarts[r['id']]
		if r['panel']:
			rapportes_de(n)[r['panel']] = 'attente'
		if motifs or r['statut'] != 'ok':
			n['pretAClore'] = False  # un écart ou un blocage annule le « prêt » posé par un rapport conforme plus tôt
			dit = '; '.join(motifs) or r['preuve'][:150]
			note(n, f"rapport {r['statut']} : {dit}", 'régisseur')
			effets.append(('notify', orch, f"{nid} : " + (f"écart sur le rapport ({r['statut']}) : {dit}" if motifs else f"rapport {r['statut']} : {dit}")
			               + f'. agence need show {nid}'))
			continue
		note(n, f"rapport conforme : HEAD {r['sha'][:7]}, poussé {r['pousse']}, worktree propre, preuve : {r['preuve'][:160]}", 'régisseur')
		if r['panel'] and r['panel'] not in n['panels']:
			n['panels'].append(r['panel'])
		effets += suite(st, n, r, orga)
	return effets + prets_a_clore(st, agents)


def prets_a_clore(st, agents):
	"""« Prêt à clore », une seule fois par besoin, quand plus rien ne suit ET qu'aucun agent du besoin ne tourne (plein tour
	ou attente de saisie) : le rapporteur lui-même a fini son tour, un autre poste peut encore travailler."""
	actifs = {a['panelId'] for a in agents if a.get('state') in ('running', 'waitingForInput')}
	effets = []
	for n in st['needs']:
		cle = f"pret:{n['id']}"
		if n['status'] == 'open' and n.get('pretAClore') and cle not in st['notified'] and not actifs & set(n['panels']):
			n['pretAClore'] = False
			st['notified'] = sorted([*st['notified'], cle])
			effets.append(('notify', st['panels'].get('orchestrator'),
			               f"{n['id']} : besoin conforme, prêt à clore (agence need show {n['id']} ; confronte à l'acceptation, puis agence need done)."))
	return effets


def suite(st, n, r, orga):
	"""Effets d'un rapport conforme : liens `from -> to` de l'orga dont le régisseur est le seul juge (clic jamais)."""
	nid, orch = n['id'], st['panels'].get('orchestrator')
	if orga is None:
		return [('notify', orch, f"{nid} : rapport conforme, orga illisible (agence org) : aucun poste lancé, à toi.")]
	roles, role = orga['org']['roles'], role_du_rapport(st, r, orga['org']['roles'])
	vivants, plafond_ = st['agentsActive'] + st['agentsWaiting'], min(plafond(st), orga.get('agents') or plafond(st))
	deja, effets, restes, engage = n.setdefault('postes', []), [], [], False
	for lien in (l for l in orga['org']['links'] if role and l['from'] == role):
		to, verif = lien['to'], lien.get('verifiedBy')
		if to in deja:
			engage = True
			continue
		if lien['click'] != 'never':
			restes.append(f"{to} (clic {CLICS[lien['click']]} : agence ask)")
		elif vivants >= plafond_:
			restes.append(f'{to} (plafond de {plafond_} agents atteint)')
		else:
			deja.append(to)
			vivants += 1
			engage = True
			effets.append(('poste', r['panel'], {'need': nid, 'role': to, 'spec': roles[to], 'de': role, 'rapport': r, 'verifie': verif == to}))
	for lien in (l for l in orga['org']['links'] if role and l['from'] == role and l.get('verifiedBy')):  # vérificateur déjà là : seulement relié
		cible = next((p for p in n['panels'] if role_du_titre(st, nid, p) == lien['verifiedBy']), None)
		cle = f"{r['panel']}>{cible}"
		if cible and r['panel'] and cible != r['panel'] and cle not in n.setdefault('verifies', []):
			n['verifies'].append(cle)
			effets.append(('verifier', r['panel'], cible))
	cle = f"reste:{nid}:{','.join(restes)}"  # un seul message par besoin et par ensemble de liens en attente
	if restes and cle not in st['notified']:
		st['notified'] = sorted([*st['notified'], cle])
		effets.append(('notify', orch, f"{nid} : rapport conforme ; à toi : {', '.join(restes)}."))
	n['pretAClore'] = not restes and not engage  # envoyé par prets_a_clore, quand plus aucun agent du besoin ne tourne
	return effets


def brief_poste(snap, n, arg):
	"""Brief du poste lancé par le régisseur, tiré du besoin et du rapport précédent (même modèle que le skill orchestrateur)."""
	import pratiques  # voir politique()
	r, spec, nid, role = arg['rapport'], arg['spec'], n['id'], arg['role']
	rapport = f"statut {r['statut']}, HEAD {r['sha'][:7]}, poussé {r['pousse']}, preuve : {r['preuve']}" \
	          + (f", non vérifié : {r['nonVerifie']}" if r.get('nonVerifie') else '') \
	          + (f", fichiers : {', '.join(r['fichiers'])}" if r.get('fichiers') else '')
	return '\n'.join([
		f"Tu es {spec.get('name') or role} pour le besoin #{nid} du projet {snap['repo']}. Tu tournes dans un terminal Cate.",
		f"But : {spec.get('mission') or n['title']}. Test d'acceptation : {n.get('acceptance') or 'non précisé'}. Arrête-toi quand : {spec.get('done')}.",
		f"Besoin : {n['title']}. Condition de fin : {n.get('doneWhen') or 'celle de la politique'}.",
		f"Rapport précédent ({arg['de']}, SHA, push et worktree propre vérifiés par le régisseur) : {rapport}.",
		pratiques.brief(politique(st=snap), nom()),
		"Interdit aussi : lancer Playwright, Electron ou l'app Cate, ouvrir une fenêtre.",
		f'D\'abord : `cate panel title "#{nid} {role}" --json` ; le panelId rendu est ton id (MOI).',
		"Doute : `agence ask --from MOI ...`, n'invente pas. Texte à publier : `agence draft new --from MOI ...`.",
		f'Fin : commit et push, worktree propre, puis `agence report {nid} --statut ok|bloque|ecart --sha <HEAD> --pousse oui|non '
		'--preuve "<commande + résultat>" [--non-verifie "..."] [--fichiers "a,b"]`. Ne te relie jamais à l\'orchestrateur.', ''])


def lancer_poste(de, arg, base=None):
	"""Même commande que l'orchestrateur (skill, étape 3) : le panneau rendu est rattaché au besoin et enregistré comme lancé.
	Refus ou délai : jamais rejoué, l'orchestrateur est prévenu (l'agent a souvent démarré quand même)."""
	snap = load(state_file(base))
	nid, role, spec = arg['need'], arg['role'], arg['spec']
	orch = snap['panels'].get('orchestrator')
	n = find(snap, 'needs', nid)
	d = os.path.join(adir(base), 'briefs')
	os.makedirs(d, exist_ok=True)
	chemin = os.path.join(d, f'{nid}-{role}.md')
	with open(chemin, 'w', encoding='utf-8') as f:
		f.write(brief_poste(snap, n, arg))
	args = ['agent', 'start', '--title', f'#{nid} {role}'] + (['--relation', 'trigger', '--link-from', orch] if orch else [])
	if valeurs(snap)['livraison.mode'] == 'pr' and 'edit' in spec['tools']:  # skill : un agent qui modifie du code a son worktree
		args += ['--new-worktree', f'{nid}-{role}']
	prompt, options, sans = f'Lis en entier {chemin} et exécute-le.', ['--model', spec['model'], '--effort', spec['effort']], False
	try:
		try:
			res = cate(*args, *options, prompt)
		except Refus as err:
			if 'no answer' in str(err) or not re.search(r'model|effort', str(err), re.I):
				raise
			res, sans = cate(*args, prompt), True  # l'app n'a pas l'option : sans elle, et noté (skill, étape 3)
	except Refus as err:
		with tx(base) as st:
			note(find(st, 'needs', nid), f'lancement du poste {role} échoué : {err}', 'régisseur')
		notify(orch, f"{nid} : rapport conforme, mais le lancement de {role} a échoué ({str(err)[:150]}). Vérifie cate agent list avant de le lancer toi-même.")
		return
	pid = (res or {}).get('panelId')
	with tx(base) as st:
		x = find(st, 'needs', nid)
		if pid and pid not in x['panels']:
			x['panels'].append(pid)
		if pid:
			launch(x, [pid])
		note(x, f'poste {role} lancé par le régisseur (panneau {pid})' + (', modèle non appliqué' if sans else ''), 'régisseur')
	if pid and arg['verifie']:
		link(de, pid, 'verify')


def run_after(effects, base=None):
	"""Joue les effets hors transaction. Ferme sans --discard ; sur refus, un agent qui attend une saisie à cet instant
	et que rien ne protège se ferme avec --discard ; le reste (plein tour, éditeur non enregistré) reste : closeFailed."""
	snap = load(state_file(base))
	failed, closed = set(), []
	for kind, panel, arg in effects:
		if kind == 'toast':
			toast(*arg)
			continue
		if kind == 'notify':
			notify(panel, arg)
			continue
		if kind == 'poste':
			lancer_poste(panel, arg, base)
			continue
		if kind == 'verifier':
			link(panel, arg, 'verify')
			continue
		if panel in snap['panels'].values():
			continue
		try:
			cate('panel', 'close', panel)
		except Refus as err:
			if 'dirty' in str(err) or '--discard' in str(err):
				try:
					if '--discard' not in str(err) or not forcable(snap, panel, arg):
						raise Refus('reste')
					cate('panel', 'close', panel, '--discard')
				except Refus:
					failed.add(arg)
			elif 'gone' not in str(err):
				log(f'fermeture de {panel} : {err}')
		if arg not in closed:
			closed.append(arg)
	live = live_rows() or {}
	retires, offers = [], []
	for nid in closed:
		r, o = fermer_worktrees(snap, nid, live, base)
		retires += r
		offers += o
	if failed or retires or offers:
		with tx(base) as st:
			for nid in failed:
				with contextlib.suppress(Refus):
					n = find(st, 'needs', nid)
					n['closeFailed'] = True
					evenement(st, f'closeFailed:{nid}', f"le besoin « {n['title']} » échoue une deuxième fois à se fermer en 24 h : revoir la fermeture ou la livraison ?")
			for nid, path, branch in retires:
				note(find(st, 'needs', nid), f'worktree {os.path.basename(path)} retiré (propre, '
				     + ('branche gardée)' if branch else 'aucun commit perdu)'), 'régisseur')
			for nid, path, branch in offers:
				n, _ = add_need(st, 'human', f'Supprimer le worktree {os.path.basename(path)} (branche {branch} mergée) ?',
				                ref=f'wt:{path}', owner=OWNER_HUMAIN, source=nid)
				n['worktree'] = {'path': path, 'branch': branch}


def worktree_ok(repo, path, branch):
	"""Preuve positive qu'on peut proposer ou supprimer : worktree sans modification, et une PR mergée dont la tête est
	le SHA actuel de la branche. « git branch --merged » ne prouve rien (une branche neuve, tip = base, y est)."""
	code, tip, _ = RUN(['git', '-C', path, 'rev-parse', 'HEAD'])
	code2, dirty, _ = RUN(['git', '-C', path, 'status', '--porcelain'])
	return bool(repo and code == 0 and code2 == 0 and not dirty.strip() and pr_mergee(repo, branch, tip.strip()))


def fermer_worktrees(snap, nid, live, base=None):
	"""Worktrees du besoin (nom « <besoin>-<rôle> », voir le skill) : ([retirés], [à proposer à l'humain]), listes de
	(besoin, chemin, branche). Jamais tant qu'un panneau vivant du besoin existe. Avec worktrees.auto (défaut oui), un
	worktree sans rien de modifié ni de non suivi est retiré par git sans --force (sa branche reste ; un détaché seulement
	si une branche locale ou origin/main porte son commit). Les autres : carte seulement si une PR mergée le prouve."""
	need = next((n for n in snap['needs'] if n['id'] == nid), None)
	if not need or any(p in live for p in need['panels']):
		return [], []
	found = worktrees_du_besoin(nid, base, detaches=True)
	if not found:
		return [], []
	auto = valeurs(snap)['worktrees.auto'] == 'oui'
	repo = gh_repo(snap)
	retires, offers = [], []
	for p, b in found:
		if auto and not worktree_sale(p) and (b or worktree_porte(p)) \
				and RUN(['git', '-C', base or root(), 'worktree', 'remove', p])[0] == 0:
			retires.append((nid, p, b))
		elif b and worktree_ok(repo, p, b):
			offers.append((nid, p, b))
	return retires, offers


def worktree_porte(path):
	"""Le commit d'un worktree détaché est porté par une branche locale ou origin/main : le retirer ne perd rien."""
	code, out, _ = RUN(['git', '-C', path, 'for-each-ref', '--contains', 'HEAD', '--count=1', '--format=%(refname)',
	                    'refs/heads', 'refs/remotes/origin/main'])
	return code == 0 and bool(out.strip())


def worktrees_du_besoin(nid, base=None, detaches=False):
	"""[(chemin, branche)] des worktrees du besoin : dans <racine>/.cate/worktrees/, nommés « <besoin>-<rôle> » (voir le
	skill) ; un worktree d'un autre dossier ou d'un autre besoin (n12-… pour n1) n'en est jamais. detaches : ceux sans
	branche en font partie, avec la branche vide."""
	base = base or root()
	code, out, _ = RUN(['git', '-C', base, 'worktree', 'list', '--porcelain'])
	if code != 0:
		return []
	dossier = os.path.realpath(os.path.join(base, '.cate', 'worktrees'))
	found = []
	for block in out.strip().split('\n\n')[1:]:  # le premier est le dépôt principal
		f = dict(line.split(' ', 1) for line in block.splitlines() if ' ' in line)
		path, branch = f.get('worktree'), (f.get('branch') or '').removeprefix('refs/heads/')
		if (path and (branch or detaches) and re.fullmatch(rf'{re.escape(nid)}-[\w.-]+', os.path.basename(path))
				and os.path.realpath(os.path.dirname(path)) == dossier):
			found.append((path, branch))
	return found


def pr_mergee(repo, branch, tip):
	"""Une PR mergée a cette branche pour tête et ce SHA pour dernier commit (un merge en rebase laisse la branche hors de
	« git branch --merged » ; une branche repartie après le merge n'est pas mergée)."""
	code, out, _ = RUN(['gh', 'pr', 'list', '-R', repo, '--head', branch, '--state', 'merged', '--json', 'number,headRefOid',
	                    '--limit', '5'], timeout=GH_TIMEOUT)
	try:
		return code == 0 and bool(tip) and any(p.get('headRefOid') == tip for p in json.loads(out))
	except (ValueError, TypeError, AttributeError):
		return False


def pluriel(n, mot):
	return f"{n} {mot}{'s' if n > 1 else ''}"


def verdict_relance(faits):
	"""(oui, lignes) : peut-on relancer Cate sans rien perdre ? Pure : les faits sont déjà lus par lire_faits_relance.
	Les lignes « non » viennent avant les lignes « info » ; sans cause bloquante, la première ligne est « oui »."""
	non, info = [], []
	if faits['running']:
		non.append(f"{pluriel(len(faits['running']), 'agent')} en plein tour ({', '.join(faits['running'])})")
	for nom_wt, sale, ahead in faits['worktrees']:
		raisons = (['modifications non commitées'] if sale else []) + ([pluriel(ahead, 'commit') + ' non poussé' + 's' * (ahead > 1)] if ahead else [])
		if raisons:
			non.append(f"worktree {nom_wt} : {', '.join(raisons)}")
	non += [f'{source} illisible ({err})' for source, err in faits['illisibles']]
	if faits['waiting']:
		n = len(faits['waiting'])
		info.append(f"{pluriel(n, 'agent')} bloqué{'s' * (n > 1)} sur une saisie, permission ou question ({', '.join(faits['waiting'])})")
	if faits['repos']:
		info.append(f"{pluriel(len(faits['repos']), 'agent')} au repos, tour fini ({', '.join(faits['repos'])})")
	info += [f'PR ouverte #{num} {titre}' for num, titre in faits['prs']]  # une PR ne se perd pas au redémarrage
	if faits['daemon'] and faits['daemon'][0] != faits['daemon'][1]:
		info.append(f"daemon à redémarrer (build {faits['daemon'][0]}, app {faits['daemon'][1]}) : terminaux et agents arrêtés")
	lignes = [f'non : {x}' for x in non] if non else ['oui']
	return not non, lignes + [f'info : {x}' for x in info]


def repo_origin(base):
	"""owner/repo du remote origin, formes ssh et https ; ValueError si origin est absent ou pas sur GitHub."""
	code, out, err = RUN(['git', '-C', base, 'remote', 'get-url', 'origin'])
	m = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', out.strip()) if code == 0 else None
	if not m:
		raise ValueError(f"remote origin illisible : {(err or out).strip() or 'vide'}")
	return m.group(1)


def lire_faits_relance(st, base=None):
	"""Lit, sans rien écrire, ce que verdict_relance juge. Une lecture en échec s'ajoute à « illisibles » (jamais un faux oui)."""
	base = base or root()
	faits = {'running': [], 'waiting': [], 'repos': [], 'worktrees': [], 'prs': [], 'daemon': None, 'illisibles': []}

	def illisible(source, err):
		faits['illisibles'].append((source, ' '.join(str(err).split()) or 'sortie vide'))

	try:
		agents = cate('agent', 'list')
		agents = agents if isinstance(agents, list) else agents.get('agents', [])
		rows = cate('panel', 'list')
		ignores = set(st['panels'].values()) | {r['panelId'] for r in rows if r.get('caller')}
		for a in agents:
			if a['panelId'] not in ignores:
				# bloqué = il attend une saisie ET ne peut pas recevoir de prompt (test de ecrans_a_lire) ; sinon son tour est fini
				cible = (faits['running'] if a.get('state') == 'running' else None if a.get('state') != 'waitingForInput'
				         else faits['repos'] if a.get('canReceivePrompt', True) else faits['waiting'])
				if cible is not None:
					cible.append(a.get('title') or a['panelId'])
	except (Refus, ValueError, TypeError, KeyError, AttributeError) as err:
		illisible('cate', err)

	code, out, err = RUN(['git', '-C', base, 'worktree', 'list', '--porcelain'])
	if code != 0:
		illisible('git', err or out)
	else:
		for block in out.strip().split('\n\n')[1:]:  # le premier est le dépôt principal
			f = dict((line.split(' ', 1) + [''])[:2] for line in block.splitlines())
			path = f.get('worktree')
			if not path or 'prunable' in f:  # dossier disparu : rien à perdre, git worktree prune le retire
				continue
			c1, dirty, e1 = RUN(['git', '-C', path, 'status', '--porcelain'])
			c2, ahead, e2 = RUN(['git', '-C', path, 'rev-list', '--count', '@{u}..HEAD'])
			if c2 != 0:  # sans upstream : les commits qu'aucune branche distante ne porte
				c2, ahead, e2 = RUN(['git', '-C', path, 'rev-list', '--count', 'HEAD', '--not', '--remotes'])
			try:
				if c1 != 0 or c2 != 0:
					raise ValueError(e1 or e2)
				faits['worktrees'].append((os.path.basename(path), bool(dirty.strip()), int(ahead)))
			except ValueError as err:
				illisible('git', f'{os.path.basename(path)} : {err}')

	try:
		repo = repo_origin(base)  # le dépôt du fork : le défaut de gh (gh repo view) vise l'upstream
		code, out, err = RUN(['gh', 'pr', 'list', '-R', repo, '--state', 'open', '--json', 'number,title,headRefName'], timeout=GH_TIMEOUT)
		if code != 0:
			raise ValueError(err or out)
		faits['prs'] = [(p['number'], p['title']) for p in json.loads(out)]
	except (ValueError, TypeError, KeyError) as err:
		illisible('gh', err)

	home = os.environ.get('CATE_HOME') or os.path.expanduser('~/.cate')
	try:
		build = None
		for f in glob.glob(os.path.join(home, 'workspaces', '*', 'runtime.json')):
			with contextlib.suppress(OSError, ValueError, AttributeError):
				with open(f) as fh:
					j = json.load(fh)
				if os.path.realpath(j['root']) == os.path.realpath(base):
					build = j['build']
					break
		if not build:
			raise ValueError('runtime.json de ce projet introuvable ou illisible')
		with open(os.path.join(home, 'runtime', 'current')) as fh:
			faits['daemon'] = (build, fh.read().strip())
	except (OSError, ValueError) as err:
		illisible('daemon', err)
	return faits


PYTHON_MIN = (3, 9)
# Réglages CLI du workspace que l'orchestrateur emploie, et leur défaut dans Cate (src/kernel/api/contract/settings.ts).
CLI_REGLAGES = {'cliEnabled': True, 'cliPanelReadEnabled': True, 'cliPanelControlEnabled': True, 'cliAgentReadEnabled': True,
                'cliAgentControlEnabled': True, 'cliTerminalReadEnabled': True, 'cliTerminalInputEnabled': False,
                'cliSkillInstallEnabled': True}
INPUT_TERMINAL = "Réglages de Cate > Workspace > CLI : cocher Terminal, colonne control (cliTerminalInputEnabled, coupé par défaut)"
MAJ_CATE = "attendre la mise à jour automatique (cate-fork-update), ou recoller la ligne d'amorçage"
# Points qui exigent un terminal Cate ou un Cate déjà démarré : `info` sous --hors-cate (l'amorçage ne lance jamais Cate).
DANS_CATE = ('terminal Cate', 'CLI livrée', 'agent start --model', 'agent usage', 'type agence', 'réglages CLI', 'skill')


def prerequis(hors_cate=False):
	"""Points de `doctor --prerequis` : (point, état ok|manque|info, bloquant, détail, commande qui règle). Lecture seule.
	hors_cate : les points de DANS_CATE sortent en `info` et `cate` n'est jamais lancé."""
	points = []

	def point(nom_, ok, bloquant, detail, commande, info=False):
		points.append({'point': nom_, 'etat': 'ok' if ok else 'info' if info else 'manque', 'bloquant': bloquant,
		               'detail': detail, 'commande': None if ok else commande})

	def aide(*args):
		if hors_cate:
			return 1, ''
		code, out, err = RUN(['cate', *args, '--help'], timeout=10)
		return code, out + err

	v = sys.version_info
	point('python3', v[:2] >= PYTHON_MIN, True, f'{v[0]}.{v[1]}.{v[2]} (3.9 au moins)', 'xcode-select --install')
	sock = os.environ.get('CATE_SOCKET')
	joignable = False
	if sock:
		with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as s:
			s.settimeout(2)
			s.connect(sock)
			joignable = True
	point('terminal Cate', joignable, True, f'socket {sock} ' + ('joignable' if joignable else 'injoignable') if sock else 'CATE_SOCKET absent',
	      'ouvrir un terminal Cate')
	runtime = os.path.join(os.environ.get('CATE_HOME') or os.path.expanduser('~/.cate'), 'runtime')
	try:
		with open(os.path.join(runtime, 'current')) as f:
			build = f.read().strip()
	except OSError:
		build = ''
	livree = bool(build) and os.path.isfile(os.path.join(runtime, build, 'agence', 'agence'))
	point('CLI livrée', livree, True, f"agence/ dans l'install {build or '(runtime/current absent)'}", MAJ_CATE)
	code, out = aide('agent', 'start')
	point('agent start --model', code == 0 and '--model' in out, True, 'cate agent start --help cite --model', MAJ_CATE)
	code, out = aide('agent', 'usage')
	point('agent usage', code == 0, True, f'cate agent usage --help : code {code}', MAJ_CATE)
	code, out = aide('panel', 'create')
	point('type agence', code == 0 and re.search(r'\bagence\b', out) is not None, True, 'cate panel create --help cite le type agence', MAJ_CATE)
	fichier = os.path.join(os.path.dirname(sock), 'settings.json') if sock else None
	try:
		if not fichier:
			raise ValueError('hors terminal Cate')
		try:
			with open(fichier) as f:
				lus = json.load(f)
		except FileNotFoundError:
			lus = {}
		if not isinstance(lus, dict):
			raise ValueError('objet attendu')
		coupes = [k for k, d in CLI_REGLAGES.items() if lus.get(k, d) is not True]
		detail = 'à false : ' + ', '.join(coupes) if coupes else 'tous actifs'
		commande = '; '.join(([SETTINGS_HINT] if set(coupes) - {'cliTerminalInputEnabled'} else [])
		                     + ([INPUT_TERMINAL] if 'cliTerminalInputEnabled' in coupes else []))
	except (OSError, ValueError) as err:
		coupes, detail, commande = [None], f'{fichier or "réglages du workspace"} illisible : {err}', SETTINGS_HINT
	point('réglages CLI', not coupes, True, detail, commande)
	import pratiques  # voir politique()
	pol = politique()
	if pol['erreur']:
		point('pratiques', False, True, pol['erreur'], 'agence pratiques check')
	else:
		fichiers = [c for c in (pratiques.fichier_dev(os.environ.get('HOME')), pratiques.fichier_projet(root())) if c and os.path.isfile(c)]
		point('pratiques', bool(fichiers), True, f"{pol['preset']} ({pol['sources']['preset'] if fichiers else 'aucun fichier'})",
		      'agence pratiques preset <nom> --dev', info=True)
	v = pol['valeurs']
	gh_requis = v['livraison.mode'] == 'pr' or v['issue'] == 'obligatoire' or bool({'pr-mergee', 'ci-verte'} & set(v['preuve'] or ()))
	code, _, err = RUN(['gh', 'auth', 'status'], timeout=10)
	point('gh', code == 0, gh_requis, 'gh auth status' + ('' if code == 0 else f' : {" ".join(err.split())[:120]}')
	      + ('' if gh_requis else ' (la politique ne demande pas GitHub)'), 'gh auth login', info=not gh_requis)
	code, out, _ = RUN(['claude', '--version'], timeout=10)
	point('claude', code == 0, True, f'claude --version : {out.strip() or "code " + str(code)}',
	      'installeur officiel de Claude Code : curl -fsSL https://claude.ai/install.sh | bash')
	statut = hooks_statut()
	point('gardes', statut == 'actif', True, f'gardes agence {statut} ({settings_defaut()})', 'agence hooks install')
	skill = os.path.join(root(), '.claude', 'skills', 'orchestrateur', 'SKILL.md')
	point('skill', os.path.isfile(skill), False, skill, "créer .claude/ dans le dépôt puis rouvrir le workspace dans Cate")
	n, source = nom_source()
	point('nom', source != 'défaut', False, f'{n} ({source})', 'git config --global agence.nom <Prénom>', info=True)
	point('Slack, Gmail', False, False, 'non lisible depuis la CLI', 'brancher les connecteurs dans Claude Code', info=True)
	if not pol['erreur'] and v['connecteurs.lecture'] + v['connecteurs.ecriture']:  # spec 012 : absent sous dev
		manques = manques_connecteurs(faits_connecteurs())
		point('connecteurs', not manques, False, ' | '.join(manques) or 'tous branchés', 'agence connecteur check', info=True)
	for p in points if hors_cate else ():
		if p['point'] in DANS_CATE:
			p.update(etat='info', detail='à vérifier dans un terminal Cate', commande='agence doctor --prerequis')
	return points


def faits_connecteurs():
	"""Connecteurs du métier actif (spec 012, FR-009) : accès lu en code (`claude mcp list`, l'environnement, le catalogue),
	présence du secret (jamais sa valeur), droits. `claude mcp list` n'est lancé que pour un connecteur mcp."""
	import metiers
	v = politique()['valeurs']
	cat = metiers.charger()
	cs = [metiers.connecteur(cat, i) for i in metiers.metier(cat, v['metier'])['connecteurs']]
	etats = {}
	if any(c['acces'] == 'mcp' for c in cs):
		code, out, err = RUN(['claude', 'mcp', 'list'], timeout=60)
		etats = metiers.etats_mcp(out) if code == 0 else {}
	faits = []
	for c in cs:
		s = c.get('secret')
		secret = {'variable': s['variable'], 'present': bool(metiers.lire_secret(s['variable'], s.get('fichier')))} if s else None
		faits.append({'id': c['id'], 'nom': c['nom'], 'acces': metiers.acces(c, etats), 'secret': secret,
		              'lecture': c['id'] in v['connecteurs.lecture'], 'ecriture': c['id'] in v['connecteurs.ecriture']})
	return faits


def ligne_connecteur(f):
	secret = f['secret'] and (f"secret présent : {f['secret']['variable']}" if f['secret']['present'] else f"secret absent : {f['secret']['variable']}")
	droits = f"lecture {'ouverte' if f['lecture'] else 'fermée'}, " + ('écriture par carte' if f['ecriture'] else 'écriture fermée')
	return f"{f['id']} ({f['nom']}) : " + ' ; '.join(x for x in (f['acces'], secret, droits) if x)


def manques_connecteurs(faits):
	return [ligne_connecteur(f) for f in faits if f['acces'] in ('mcp absent',) or f['acces'].startswith('mcp non connecté')
	        or (f['secret'] and not f['secret']['present'])]


def cmd_connecteur(a):
	"""agence connecteur check [--json] : une ligne par connecteur du métier actif (lecture seule)."""
	import metiers
	try:
		faits = faits_connecteurs()
	except metiers.Invalide as err:
		raise Env(f'catalogue des connecteurs refusé : {err}')
	if a.json:
		print(json.dumps(faits, ensure_ascii=False, indent=1))
		return 0
	m = metiers.metier(metiers.charger(), politique()['valeurs']['metier'])
	lignes = list(map(ligne_connecteur, faits)) + [f"panneau {p['type']} : {p['cible']}" for p in m['panneaux']]  # FR-010
	print('\n'.join(lignes) or f"aucun connecteur pour le métier {m['id']}")
	return 0


def cmd_doctor(a):
	if a.prerequis:
		points = prerequis(a.hors_cate)
		ok = not any(p['bloquant'] and p['etat'] == 'manque' for p in points)
		if a.json:
			print(json.dumps({'ok': ok, 'points': points}, ensure_ascii=False))
		else:
			for p in points:
				print('\t'.join([p['etat'], p['point'], p['detail']] + ([f"→ {p['commande']}"] if p['commande'] else [])))
		return 0 if ok else 1
	require_cate()
	oui, lignes = verdict_relance(lire_faits_relance(load()))
	print('\n'.join(lignes))
	return 0 if oui else 1


def read_token_stdin():
	"""Jeton des formulaires donné par le processus parent : première ligne de stdin, 24 caractères au moins."""
	token = sys.stdin.readline().strip()
	if len(token) < 24:
		raise Env('--token-stdin : jeton d\'au moins 24 caractères attendu sur la première ligne de stdin')
	return token


def lire_mesures():
	"""Les lignes de cate agent usage par panneau d'agent vivant (coût, jetons, contextTokens quand Cate le rend) ; None si refusé ou illisible."""
	try:
		rows = cate('agent', 'usage')
	except Refus:
		return None
	if not isinstance(rows, list):
		return None
	return {r['panelId']: r for r in rows if isinstance(r, dict) and 'panelId' in r}


def couts(mesures):
	"""Coût (dollars équivalent API) par panneau ; None si les mesures n'ont pas pu être lues."""
	return None if mesures is None else {p: r.get('costUsd') for p, r in mesures.items()}


def contexte(mesures, p):
	"""contextTokens du panneau dans les lignes de cate agent usage ; None s'il manque ou n'est pas un nombre positif."""
	v = ((mesures or {}).get(p) or {}).get('contextTokens')
	return v if _nombre(v) and v >= 0 else None


def lire_usage():
	return couts(lire_mesures())


DONNEES = {'t': 0.0, 'h': None}  # dernière écriture de donnees.json : heure et empreinte du contenu utile
DONNEES_PAUSE = 15  # s : chaque écriture dans le dossier d'un panneau le recharge (moins de 2 s), donc pas plus d'une par 15 s


def ecrire_donnees(mesures, maintenant):
	"""Écrit ~/.cate/panneaux/cercle/donnees.json pour le panneau perso Cercle, qui ne lit que son dossier.
	Rien si le dossier n'existe pas, si le contenu n'a pas changé ou si la dernière écriture date de moins de 15 s.
	Le fichier temporaire est dans le dossier parent : seul le rename touche le dossier surveillé."""
	dossier = os.path.join(os.environ.get('HOME') or '', '.cate', 'panneaux', 'cercle')
	if not os.path.isdir(dossier) or maintenant - DONNEES['t'] < DONNEES_PAUSE:
		return
	utile = {'usage': None if mesures is None else list(mesures.values()), 'bilan': bilan(root(), JOURS_BILAN, maintenant)}
	h = hashlib.sha256(json.dumps(utile, sort_keys=True).encode()).hexdigest()
	if h == DONNEES['h']:
		return
	tmp = None
	try:
		fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dossier), prefix='.tmp-donnees-')
		with os.fdopen(fd, 'w', encoding='utf-8') as f:
			json.dump({'ecritA': datetime.fromtimestamp(maintenant, timezone.utc).isoformat(timespec='seconds'), **utile}, f, ensure_ascii=False)
		os.replace(tmp, os.path.join(dossier, 'donnees.json'))
		DONNEES.update(t=maintenant, h=h)
	except (OSError, Refus, ValueError) as err:
		if tmp:
			with contextlib.suppress(OSError):
				os.remove(tmp)
		DONNEES['t'] = maintenant  # un échec ne se rejoue pas à chaque tour
		log(f'donnees.json : {err}')


def un_tour():
	rows = live_rows()
	if rows is None:
		raise Refus('cate panel list illisible : tour sauté')
	agents = cate('agent', 'list')
	agents = agents if isinstance(agents, list) else agents.get('agents', [])
	snap = load()
	gh, merges = lire_github(snap)  # hors transaction : un gh lent ne bloque ni la boucle ni les clics
	perimes = brouillons_perimes(snap, time.time())  # idem
	# ponytail: lecture en série, 5 s au pire par agent bloqué (6 au plus) ; en parallèle si ça gêne
	screens = {p: lire_ecran(p) for p in ecrans_a_lire(snap, agents)}  # hors transaction aussi
	mesures = lire_mesures()  # idem : une lecture par tour, None si Cate la refuse
	usage = couts(mesures)
	garde = hooks_statut()  # gardes du HOME courant, lus hors transaction ; le panneau affiche une bannière sauf « actif »
	pol = politique(st=snap)  # invalide : neutre et erreur publiée, le tour continue
	ecarts = {r['id']: verifier_rapport(snap, r) for r in snap['rapports']}  # git hors transaction
	orga = orga_lue() if any(r['statut'] == 'ok' and not ecarts[r['id']] for r in snap['rapports']) else None  # node seulement si un lien peut jouer
	with tx() as st:
		st['titles'] = {p: r.get('title') or '' for p, r in rows.items()}
		st['ghRepo'] = snap['ghRepo'] or st['ghRepo']
		st['humain'] = nom()  # nom de l'humain, publié au panneau
		merge_apply(st, merges)
		perimes_apply(st, perimes, time.time())
		st['garde'] = garde
		st['pratiques'] = publier(pol)
		effects = tick(st, set(rows), agents, gh, time.time(), screens, rows, usage, mesures)
		apply(st, effects)
		apply(st, rapports_tour(st, ecarts, orga, agents))
		fiches_tour(st)
		orch = st['panels'].get('orchestrator')
	for eff in effects:
		log(f'{eff[0]} {eff[1]} {eff[2]}')
	try:  # le suivi des besoins reste prioritaire : un journal qui échoue ne tue pas le tour
		declencheurs_tour(root(), {'orchestrateur': orch, 'agents': agents, 'usage': mesures,
		                           'actifs': pol['valeurs']['declencheurs.actifs']}, time.time())
	except (Refus, OSError) as err:
		log(f'déclencheurs : {err}')
	ecrire_donnees(mesures, time.time())


def cmd_watch(a):
	global TOKEN, PAGES
	require_cate()
	# Projet neuf : le setup attend le régisseur avant que
	# l'orchestrateur lance « agence boot » ; le régisseur prend alors le port lui-même.
	with tx() as st:
		if not st['port']:
			st['port'] = free_port()
	if a.token_stdin:
		TOKEN = read_token_stdin()
		PAGES = False
	try:
		server = http.server.ThreadingHTTPServer(('127.0.0.1', st['port']), Pages)
	except OSError as err:
		raise Env(f"régisseur déjà actif sur {st['port']} ({err.strerror})")
	threading.Thread(target=server.serve_forever, daemon=True).start()
	stop = threading.Event()
	if a.token_stdin:  # fin de stdin = le parent est mort : on s'arrête avec lui
		threading.Thread(target=lambda: (sys.stdin.read(), stop.set()), daemon=True).start()
	log(f"régisseur sur http://127.0.0.1:{st['port']}/ (Ctrl-C pour arrêter)")
	while not stop.is_set():
		try:
			un_tour()
		except Refus as err:
			log(str(err))
		stop.wait(a.interval)
	server.shutdown()
	return 0


# ---------- déclencheurs : évaluateur, journal, bilan (spec 004, lot 2) ----------
# Une fonction pure décide sur des instantanés déjà lus (agents, usage, journal, horloge) : ni modèle, ni appel à cate.
# Lot 2 : rien ne part. Une condition vraie donne `blanc`, journalisé avec la mesure avant (FR-020).

TABLE_DECLENCHEURS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'declencheurs.json')
CHAMPS_TABLE = ('id', 'commande', 'nom', 'agentId', 'condition', 'donnee', 'seuil', 'classe', 'repos', 'plafond', 'indicateur', 'hypothese')
SETUP_JAMAIS_EN_A = ('learn', 'audit-config', 'update-config', 'fewer-permission-prompts', 'autocompact', 'skill-creator', 'claude-md-improver')  # FR-006
MESURES = ('contextTokens', 'inputTokens', 'outputTokens', 'costUsd')
CLES_LIGNE = ('ts', 'commande', 'classe', 'decision', 'panneau', 'raison', 'avant', 'apres', 'verdict')
DECISIONS = ('envoyer', 'carte', 'attendre', 'blanc', 'sans-mesure')
VERDICTS = ('reussi', 'echec', 'partiel', 'sans-mesure', 'blanc', 'ignoree', 'refusee')
RAISON_RE = re.compile(r'ctx>=\d+|merge:\d+|7j|friction:\d+|repos|plafond|occupe|ctx-absent')  # liste fermée : des codes et leurs nombres, jamais un texte
COMMANDE_RE = re.compile(r'/?[a-z][a-z0-9-]*')
PANNEAU_RE = re.compile(r'[0-9a-f-]{8,64}')
FICHIER_JOURNAL_RE = re.compile(r'\d{4}-\d{2}-\d{2}\.jsonl')
JOURS_JOURNAL_DECL = 90  # rétention du journal des déclencheurs : un seuil se révise sur des semaines
JOURS_BILAN = 30
DELAI_VERDICT = 60  # secondes : deux tours du régisseur (30 s chacun par défaut) # ponytail: horloge, pas un compteur de tours ; compteur si --interval change
PURGE_FAITE = {}  # racine -> jour de la dernière purge : au démarrage du régisseur, puis une fois par jour


def _nombre(v):
	return type(v) in (int, float) and math.isfinite(v)


def _epoch(ts):
	try:
		d = datetime.fromisoformat(ts)
	except (TypeError, ValueError):
		return None
	return d.timestamp() if d.tzinfo else None


def _jour_local(epoch):
	return datetime.fromtimestamp(epoch).strftime('%Y-%m-%d')


def _iso(epoch):
	return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec='seconds')


def charger_table(path=None):
	"""La table des déclencheurs (un fichier de données) ; refus au chargement si une ligne manque d'un champ ou range une commande de setup en classe A."""
	try:
		with open(path or TABLE_DECLENCHEURS) as f:
			rows = json.load(f)
	except (OSError, ValueError) as err:
		raise Refus(f'table des déclencheurs illisible : {err}')
	if not isinstance(rows, list) or not rows:
		raise Refus('table des déclencheurs : une liste de lignes attendue')
	vus = set()
	for r in rows:
		ident = r.get('id', '?') if isinstance(r, dict) else '?'
		if not isinstance(r, dict) or any(k not in r for k in CHAMPS_TABLE):
			manque = [k for k in CHAMPS_TABLE if not isinstance(r, dict) or k not in r]
			raise Refus(f'table des déclencheurs : {ident} sans {", ".join(manque) or "champs"}')
		textes = all(isinstance(r[k], str) and r[k].strip() for k in ('id', 'commande', 'nom', 'agentId', 'condition', 'donnee', 'indicateur'))
		seuil_ok = r['seuil'] is None or _nombre(r['seuil'])
		entiers = type(r['repos']) is int and r['repos'] >= 0 and type(r['plafond']) is int and r['plafond'] >= 1
		if not (textes and seuil_ok and entiers and r['classe'] in ('A', 'B') and type(r['hypothese']) is bool):
			raise Refus(f'table des déclencheurs : {ident} a un champ invalide')
		if r['id'] in vus:
			raise Refus(f'table des déclencheurs : {ident} en double')
		vus.add(r['id'])
		if r['classe'] == 'A' and r['commande'].strip().lstrip('/').lower() in SETUP_JAMAIS_EN_A:
			raise Refus(f"table des déclencheurs : {r['commande']!r} change le setup, classe B seulement (jamais seule)")
	return rows


def _cond_contexte_repos(t, inst, journal, maintenant):
	"""T1 : l'orchestrateur est au repos et son contexte dépasse le seuil."""
	panneau = inst.get('orchestrateur')
	agent = next((a for a in inst.get('agents') or [] if isinstance(a, dict) and a.get('panelId') == panneau), None)
	if not panneau or agent is None or agent.get('agentId') != t['agentId']:
		return None
	usage = inst.get('usage')
	brut = usage.get(panneau) if isinstance(usage, dict) else None
	brut = brut if isinstance(brut, dict) else {}
	avant = {k: brut[k] if _nombre(brut.get(k)) else None for k in MESURES}  # champ absent : null, jamais une erreur

	def rendre(decision, raison):
		return {'declencheur': t['id'], 'commande': t['commande'], 'classe': t['classe'], 'decision': decision,
		        'panneau': panneau, 'raison': raison, 'avant': avant}

	ici = [l for l in journal if l['commande'] == t['commande'] and l['panneau'] == panneau]
	aujourdhui = _jour_local(maintenant)
	du_jour = [l for l in ici if _jour_local(_epoch(l['ts']) or 0) == aujourdhui]
	ctx = avant['contextTokens']
	if ctx is None:
		return rendre('rien', None) if any(l['decision'] == 'sans-mesure' for l in du_jour) else rendre('sans-mesure', 'ctx-absent')
	if ctx <= t['seuil']:
		return rendre('rien', None)
	raison = 'ctx>=%d' % t['seuil']
	jouees = [l for l in ici if l['decision'] in ('blanc', 'envoyer')]
	derniere = max((_epoch(l['ts']) or 0 for l in jouees), default=None)
	if derniere is not None and maintenant - derniere < t['repos']:  # une horloge qui recule donne un écart négatif : repos non écoulé
		return rendre('attendre', 'repos')
	if len([l for l in jouees if l in du_jour]) >= t['plafond']:
		return rendre('attendre', 'plafond')
	if agent.get('state') != 'waitingForInput' or agent.get('canReceivePrompt') is not True or agent.get('prompts'):
		return rendre('attendre', 'occupe')  # en tour, bloqué sur une confirmation ou une file non vide : jamais de commande de contexte
	return rendre('blanc', raison)  # ponytail: toujours à blanc en lot 2 ; `envoyer` quand la commande est activée pour le projet (lot 3)


CONDITIONS = {'contexte-repos': _cond_contexte_repos}  # T2, T3 : spec 004 lot 4 ; T4 à T10 sans condition


def evaluer(instantane, table, journal, maintenant):
	"""Fonction pure : une décision par ligne citée dans instantane['actifs'] (`declencheurs.actifs` de la politique)
	dont la condition existe. Ni entrée-sortie, ni modèle, ni cate."""
	actifs = instantane.get('actifs') or ()
	decisions = []
	for t in table:
		condition = CONDITIONS.get(t['condition'])
		if condition and t['id'] in actifs:
			d = condition(t, instantane, journal, maintenant)
			if d:
				decisions.append(d)
	return decisions


def verdict_pour(avant, apres):
	"""Contexte après au plus 50 % de l'avant : réussi ; au moins 80 % : échec ; entre les deux : partiel. Sans mesure des deux côtés : sans-mesure."""
	a, b = (m.get('contextTokens') if isinstance(m, dict) else None for m in (avant, apres))
	if not _nombre(a) or not _nombre(b) or a <= 0:
		return 'sans-mesure'
	return 'reussi' if b * 10 <= a * 5 else 'echec' if b * 10 >= a * 8 else 'partiel'  # ponytail: seuils de T1 en dur ; dans la table quand T4 sera actif


# ---- journal : un fichier par jour, ajout seul, des codes et des nombres ----

def journal_dir(base=None):
	return os.path.join(os.path.dirname(state_file(base)), 'declencheurs')


def _valider_ligne(l):
	"""Rend l'instant de la ligne (secondes) ou refuse : le schéma est fermé, aucun texte libre n'entre."""
	if not isinstance(l, dict) or set(l) != set(CLES_LIGNE):
		raise Refus('ligne de journal : champs attendus ' + ', '.join(CLES_LIGNE))
	instant = _epoch(l['ts'])

	def mesure_ok(m):
		return isinstance(m, dict) and set(m) == set(MESURES) and all(v is None or _nombre(v) for v in m.values())

	def court(v, motif):
		return isinstance(v, str) and motif.fullmatch(v) is not None

	if instant is None or not court(l['commande'], COMMANDE_RE) or l['classe'] not in ('A', 'B') or l['decision'] not in DECISIONS \
	   or not court(l['panneau'], PANNEAU_RE) or not court(l['raison'], RAISON_RE) or not mesure_ok(l['avant']) \
	   or not (l['apres'] is None or mesure_ok(l['apres'])) or not (l['verdict'] is None or l['verdict'] in VERDICTS):
		raise Refus('ligne de journal refusée : un code, un nombre ou une date attendus, jamais un texte libre')
	return instant


def journal_ecrire(base, l):
	instant = _valider_ligne(l)
	d = journal_dir(base)
	os.makedirs(d, mode=0o700, exist_ok=True)
	os.chmod(d, 0o700)
	fd = os.open(os.path.join(d, _jour_local(instant) + '.jsonl'), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)  # ponytail: un seul écrivain (le régisseur), pas de verrou
	try:
		os.fchmod(fd, 0o600)
		os.write(fd, (json.dumps(l, ensure_ascii=False) + '\n').encode())
	finally:
		os.close(fd)


def _fichiers_journal(base):
	"""(nom, chemin) des fichiers réguliers du dossier, dans l'ordre des noms ; rien si le dossier n'existe pas."""
	d = journal_dir(base)
	try:
		noms = sorted(os.listdir(d))
	except OSError:
		return []
	return [(n, os.path.join(d, n)) for n in noms if os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))]


def journal_lire(base, jours, maintenant):
	"""(lignes, nombre de lignes illisibles) d'aujourd'hui et des `jours` jours d'avant ; une ligne illisible est ignorée, jamais réparée."""
	debut = _jour_local(maintenant - jours * 86400)
	lignes, illisibles = [], 0
	for nom, chemin in _fichiers_journal(base):
		if not FICHIER_JOURNAL_RE.fullmatch(nom) or nom[:10] < debut:
			continue
		with open(chemin, encoding='utf-8', errors='replace') as f:
			for brut in f:
				if not brut.strip():
					continue
				try:
					l = json.loads(brut)
					_valider_ligne(l)
				except (ValueError, Refus):
					illisibles += 1
					continue
				lignes.append(l)
	return lignes, illisibles


def journal_purger(base, maintenant):
	"""Supprime les fichiers de plus de 90 jours, sur le NOM (la date locale), jamais sur mtime. Rend (supprimés, noms invalides) ; un nom invalide reste."""
	aujourdhui = datetime.fromtimestamp(maintenant).date()
	supprimes, invalides = [], []
	for nom, chemin in _fichiers_journal(base):
		try:
			jour = datetime.strptime(nom[:-6], '%Y-%m-%d').date() if FICHIER_JOURNAL_RE.fullmatch(nom) else None
		except ValueError:
			jour = None
		if jour is None:
			invalides.append(nom)
		elif (aujourdhui - jour).days > JOURS_JOURNAL_DECL:
			os.remove(chemin)
			supprimes.append(nom)
	return supprimes, invalides


def resoudre_verdicts(base, instantane, maintenant):
	"""Deux tours après un envoi, relit la mesure du panneau : la ligne reçoit `apres` et son verdict. Rend le nombre de lignes résolues."""
	usage = instantane.get('usage')
	fait = 0
	for nom, chemin in _fichiers_journal(base):
		if not FICHIER_JOURNAL_RE.fullmatch(nom) or nom[:10] < _jour_local(maintenant - 86400):
			continue
		sortie, change = [], False
		with open(chemin, encoding='utf-8', errors='replace') as f:
			for brut in f.read().splitlines():
				try:
					l = json.loads(brut)
					instant = _valider_ligne(l)
				except (ValueError, Refus):
					sortie.append(brut)  # une ligne illisible reste telle quelle
					continue
				if l['decision'] == 'envoyer' and l['verdict'] is None and maintenant - instant >= DELAI_VERDICT:
					m = usage.get(l['panneau']) if isinstance(usage, dict) else None
					m = m if isinstance(m, dict) else {}
					l['apres'] = {k: m[k] if _nombre(m.get(k)) else None for k in MESURES}
					l['verdict'] = verdict_pour(l['avant'], l['apres'])
					change, fait = True, fait + 1
					brut = json.dumps(l, ensure_ascii=False)
				sortie.append(brut)
		if change:
			fd, tmp = tempfile.mkstemp(dir=os.path.dirname(chemin), prefix='tmp-journal-')
			with os.fdopen(fd, 'w', encoding='utf-8') as f:
				f.write('\n'.join(sortie) + '\n')
			os.chmod(tmp, 0o600)
			os.replace(tmp, chemin)
	return fait


def declencheurs_tour(base, instantane, maintenant):
	"""Un tour : purge (démarrage, puis une fois par jour), verdicts dus, évaluation, journal. Rend toutes les décisions, `rien` compris.
	Un `attendre` identique à la dernière ligne du même panneau n'est pas répété (rafale)."""
	try:
		table = charger_table()
	except Refus as err:
		log(f'déclencheurs : {err}')
		return []
	jour = _jour_local(maintenant)
	if PURGE_FAITE.get(base) != jour:
		PURGE_FAITE[base] = jour
		for nom in journal_purger(base, maintenant)[1]:
			log(f'déclencheurs : fichier ignoré dans le journal (nom invalide) : {nom}')
	resoudre_verdicts(base, instantane, maintenant)
	journal = journal_lire(base, 1, maintenant)[0]
	decisions = evaluer(instantane, table, journal, maintenant)
	for d in decisions:
		if d['decision'] == 'rien':
			continue
		dernier = next((l for l in reversed(journal) if (l['commande'], l['panneau']) == (d['commande'], d['panneau'])), None)
		if d['decision'] == 'attendre' and dernier and (dernier['decision'], dernier['raison']) == ('attendre', d['raison']):
			continue
		l = {'ts': _iso(maintenant), 'commande': d['commande'], 'classe': d['classe'], 'decision': d['decision'], 'panneau': d['panneau'],
		     'raison': d['raison'], 'avant': d['avant'], 'apres': None,
		     'verdict': d['decision'] if d['decision'] in ('blanc', 'sans-mesure') else None}
		journal_ecrire(base, l)
		journal.append(l)
	return decisions


# ---- bilan ----

def _mediane(valeurs):
	if not valeurs:
		return None
	m = statistics.median(valeurs)
	return int(m) if m == int(m) else m


def bilan(base, jours, maintenant):
	"""Par commande : décisions, réussites, échecs, ignorées, refusées, gain médian. Aucun identifiant de panneau, aucune raison : des nombres."""
	lignes, illisibles = journal_lire(base, jours, maintenant)
	lignes.sort(key=lambda l: _epoch(l['ts']))
	par = {}
	for l in lignes:
		par.setdefault(l['commande'], []).append(l)
	commandes, propositions = [], []
	import pratiques  # voir politique()
	actifs = pratiques.charger(base, os.environ.get('HOME'))['valeurs']['declencheurs.actifs']
	try:
		table = [t for t in charger_table() if t['id'] in actifs]  # une ligne désactivée ne propose aucun seuil
	except Refus:
		table = []
	for commande, ls in sorted(par.items()):
		verdict = lambda v: len([l for l in ls if l['verdict'] == v])
		jouees = [l for l in ls if l['verdict'] in ('reussi', 'echec', 'partiel')]
		gains = [l['avant']['contextTokens'] - l['apres']['contextTokens'] for l in jouees
		         if l['apres'] and _nombre(l['avant']['contextTokens']) and _nombre(l['apres']['contextTokens'])]
		blancs = [l['avant']['contextTokens'] for l in ls if l['decision'] == 'blanc' and l['avant']['contextTokens'] is not None]
		commandes.append({
			'commande': commande,
			'decisions': len([l for l in ls if l['decision'] in ('envoyer', 'carte', 'blanc')]),
			'blancs': len([l for l in ls if l['decision'] == 'blanc']),
			'reussis': verdict('reussi'), 'echecs': verdict('echec'), 'partiels': verdict('partiel'),
			'ignorees': verdict('ignoree'), 'refusees': verdict('refusee'),
			'taux': round(verdict('reussi') / len(jouees), 3) if jouees else None,
			'gain_median': _mediane(gains), 'contexte_median_blanc': _mediane(blancs)})
		t = next((t for t in table if t['commande'] == commande and t['condition'] == 'contexte-repos'), None)
		derniers = jouees[-5:]
		echecs = len([l for l in derniers if l['verdict'] == 'echec'])
		if t and echecs >= 3:  # le seuil est une hypothèse : la proposition se calcule, l'humain change la ligne de données ou dit non
			propositions.append('seuil de %s : %d vers %d, %d échecs sur %d' % (commande, t['seuil'], round(t['seuil'] * 1.25 / 10000) * 10000, echecs, len(derniers)))
	return {'jours': jours, 'illisibles': illisibles, 'commandes': commandes, 'propositions': propositions}


def bilan_texte(b):
	if not b['commandes']:
		sortie = [f"aucun déclenchement journalisé sur {pluriel(b['jours'], 'jour')}"]
	else:
		sortie = []
		for c in b['commandes']:
			taux = 'taux %d %%' % round(c['taux'] * 100) if c['taux'] is not None else 'taux inconnu'
			gain = 'gain médian %d jetons' % c['gain_median'] if c['gain_median'] is not None else 'gain inconnu'
			blanc = ', contexte médian à blanc %d' % c['contexte_median_blanc'] if c['contexte_median_blanc'] is not None else ''
			sortie.append('%s : %s (dont %d à blanc), %d réussie%s, %d échec%s, %d partielle%s, %d ignorée%s, %d refusée%s, %s, %s%s' % (
				c['commande'], pluriel(c['decisions'], 'décision'), c['blancs'], c['reussis'], 's' if c['reussis'] > 1 else '',
				c['echecs'], 's' if c['echecs'] > 1 else '', c['partiels'], 's' if c['partiels'] > 1 else '',
				c['ignorees'], 's' if c['ignorees'] > 1 else '', c['refusees'], 's' if c['refusees'] > 1 else '', taux, gain, blanc))
	sortie += ['proposition : ' + p for p in b['propositions']]
	if b['illisibles']:
		sortie.append('%s illisible%s ignorée%s' % (pluriel(b['illisibles'], 'ligne'), 's' if b['illisibles'] > 1 else '', 's' if b['illisibles'] > 1 else ''))
	return '\n'.join(sortie)


def jours_bilan(v):
	if not (v.isascii() and v.isdigit()) or not 1 <= int(v) <= JOURS_JOURNAL_DECL:
		raise argparse.ArgumentTypeError(f'entier de 1 à {JOURS_JOURNAL_DECL} attendu, reçu {v!r}')
	return int(v)


def cmd_declencheurs(a):
	"""`agence declencheurs bilan` : lecture seule du journal du projet, sans cate ; n'écrit ni état ni journal."""
	b = bilan(root(), a.jours, time.time())
	print(json.dumps(b, ensure_ascii=False) if a.json else bilan_texte(b))
	return 0


# ---------- garde (hook PreToolUse) ----------

def decision(kind, reason):
	return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': kind,
	                               'permissionDecisionReason': reason}}


FETCH_RE = re.compile(r'\b(curl|wget|http|https|xh|nc|python3?|node|ruby|perl|open|osascript)\b')
WRITE_RE = re.compile(r'(>|sed -i|\btee\b|\bmv\b|\bcp\b|\brm\b|python|perl|truncate)')
OUTIL_RE = re.compile(r'(sed -i|\btee\b|\bmv\b|\bcp\b|\brm\b|python|perl|truncate)')


def ecrit(cmd, nom):
	"""Vrai si une commande simple de `cmd` écrit le fichier `nom` (regex) : redirection vers lui, ou outil d'écriture
	dans la même commande que son nom. Une lecture (`jq ... 2>/dev/null`, `| python3`, `> /tmp/x`) n'écrit pas (issue 170).
	ponytail: lecture lexicale, `F=state.json; rm $F` passe ; quote non fermée : la ligne entière, comme avant."""
	try:
		lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
		lex.whitespace_split = True
		mots = list(lex)
	except ValueError:
		return bool(re.search(nom, cmd) and WRITE_RE.search(cmd))
	commandes, courante = [], []
	for mot in mots:  # ;, &&, ||, |, &, ( et ) séparent ; > et < restent dans la commande
		if mot and set(mot) <= set('();|&') and mot != '&':
			commandes.append(courante)
			courante = []
		else:
			courante.append(mot)
	commandes.append(courante)
	return any(re.search(nom, c) and (OUTIL_RE.search(c) or re.search(r'>\s*\S*' + nom, c))
	           for c in (' '.join(m) for m in commandes))
PAGE_DENY = "Les pages du régisseur sont pour l'humain : un agent ne clique pas à sa place."
STATE_DENY = "state.json s'écrit seulement par la CLI agence."
PRATIQUES_DENY = "La politique (pratiques.json) se règle seulement par l'humain : agence pratiques set, unset ou preset."
PRATIQUES_RE = re.compile(r'\bagence(\.py)?\s+(pratiques\s+(set|unset|preset)\b|start\b.*--max-agents\b)')
POLITIQUES = ('.cate/tmp/agence/pratiques.json', '.config/agence/pratiques.json')
BACKLOG_DENY = "backlog.json et decisions.json s'écrivent seulement par la CLI : agence fiche, agence decision."
REGISTRES = ('.cate/tmp/agence/backlog.json', '.cate/tmp/agence/decisions.json')
# Ce qui lance, relie, commande ou ferme du travail (spec 010, FR-002 ; agent send : spec 009, FR-003) :
# seules commandes où la garde sonde l'appelant.
# Lu sur lance() : continuations de ligne jointes, flags globaux retirés (cate les accepte avant et entre les mots).
LANCE_RE = re.compile(r'\bcate\s+(agent\s+(start|send|interrupt)|panel\s+(create|link|unlink|close|group)'
                      r'|terminal\s+(type|press|send|create))\b'
                      r'|\bagence(\.py)?\s+(need\s+add|ask\b.*--merge|draft\s+new)\b', re.S)
SETUP_RE = re.compile(r'\bagence(\.py)?\s+(start|boot)\b')  # ce que l'agent de setup ne lance pas non plus (spec 015, FR-009)
GLOBAUX_RE = re.compile(r'(?<=\s)(--json|--help|-h|--version)(?=\s|$)')


def lance(cmd):
	return LANCE_RE.search(GLOBAUX_RE.sub(' ', re.sub(r'\\\r?\n', ' ', cmd)))


PLAFOND_AVERTI = {'systemMessage': "Garde de plafond d'agents : état de l'agence illisible, lancement non vérifié."}


MESSAGE_RE = re.compile(r'(\bcate\s+agent\s+send\b[^;&|\n"\']*)("(?:[^"\\]|\\.)*"|\'[^\']*\')', re.S)


def sans_message(cmd):
	"""Vide le texte cité d'un `cate agent send` : c'est un message, pas une écriture (issue 170). Le reste de la
	ligne (`&& echo x > fichier`) reste lu. ponytail: un seul argument cité, un message en heredoc reste lu en entier."""
	# entre guillemets doubles le shell exécute $(...) et les accents graves : ce texte reste lu
	return MESSAGE_RE.sub(lambda m: m.group(0) if m.group(2)[0] == '"' and ('$(' in m.group(2) or '`' in m.group(2))
	                      else m.group(1) + '""', cmd)


TEXTE_RE = re.compile(r'(\bagence(?:\.py)?\s+(?:fiche|decision)\b)((?:[^;&|\n"\']|"(?:[^"\\]|\\.)*"|\'[^\']*\')*)', re.S)
CITE_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', re.S)


def sans_texte(cmd):
	"""Vide les textes cités d'un `agence fiche` ou `agence decision` (note, titre, pourquoi, vision) : ce sont des
	données, pas une commande (issue 212). La suite de la ligne reste lue, comme une substitution entre guillemets doubles."""
	def vide(c):
		t = c.group(0)
		return t if t[0] == '"' and ('$(' in t or '`' in t) else '""'
	return TEXTE_RE.sub(lambda m: m.group(1) + CITE_RE.sub(vide, m.group(2)), cmd)


def demarre(cmd):
	m = lance(cmd)
	return bool(m) and m.group(2) == 'start'


def garde_plafond(st):
	"""`cate agent start` (spec 013, FR-002) : deny quand le dernier compte publié par le régisseur atteint agents.max ;
	compte ou plafond illisible : aucune décision, un avertissement. Ne compte pas elle-même : une seule source.
	Aucun tour encore (rien publié) : aucune décision, le compte est nul. Lit la valeur publiée, jamais pratiques.py :
	les gardes n'en dépendent pas."""
	if st.get('pratiques') is None:
		return None
	try:
		v, w, maxi = st['agentsActive'], st['agentsWaiting'], st['pratiques']['valeurs']['agents.max']
	except (KeyError, TypeError):
		return PLAFOND_AVERTI
	if not all(type(x) is int for x in (v, w, maxi)):
		return PLAFOND_AVERTI
	if v + w < maxi:
		return None
	return decision('deny', f'Plafond atteint : {v + w} agents vivants sur {maxi} (dernier compte publié par le régisseur). '
	                        f"Ferme un agent fini ou mets la tâche en file ; seul {nom()} relève le plafond (réglage « Agents en même temps » du panneau agence).")


def send_match(st, tool, ti, cible=None):
	"""Brouillon cliqué, pas encore utilisé, besoin ouvert, dont la cible et le texte sont exactement ceux de l'envoi.
	cible : carte d'écriture outil:<connecteur>:<outil> (spec 012), arguments comparés sous forme canonique."""
	for d in st['drafts']:
		if d['statut'] != 'envoyer' or d.get('allowed') or d['texte'] is None:
			continue
		with contextlib.suppress(Refus):
			if find(st, 'needs', d['needId'])['status'] != 'open':
				continue
		if cible:
			import metiers  # seulement pour une carte : l'envoi Slack ou mail n'en dépend pas
			with contextlib.suppress(ValueError):
				if d['cible'] == cible and metiers.canonique(json.loads(d['texte'])) == metiers.canonique(ti):
					return d
		elif d['cible'].startswith('mail:'):
			if (ti.get('to') == [d['cible'][5:]] and not ti.get('cc') and not ti.get('bcc') and not ti.get('htmlBody')
					and not ti.get('draftId') and not ti.get('attachments')
					and d['texte'] == (ti.get('body') or '').strip() and (not d['titre'] or d['titre'] == ti.get('subject'))):
				return d
	return None


AUCUNE = {'hookSpecificOutput': {'hookEventName': 'PreToolUse'}}  # mode send, aucune décision : le flux normal de Claude Code


def envoi_ask(tool):
	return decision('ask', f'Envoi au nom de {nom()} ({tool}) : brouillon seulement, {nom()} confirme chaque envoi '
	                       "(seul un brouillon agence cliqué, cible et texte identiques, passe sans question).")


def _base(payload):
	"""Racine du projet orchestré de l'appel (dépôt principal pour un worktree) ; None hors projet orchestré."""
	base = os.environ.get('CLAUDE_PROJECT_DIR') or payload.get('cwd') or os.getcwd()
	if not os.path.isfile(state_file(base)):
		base = main_repo(base) or base
	return base if os.path.isfile(state_file(base)) else None


def garde_envoi(payload, tool, ti):
	"""Mode send. Envoi Slack ou mail (ENVOI_MATCHER) : allow sur brouillon cliqué identique, sinon ask. Outil d'un
	serveur déclaré par un connecteur (spec 012, FR-003) : lecture ouverte, aucune décision (None) ; lecture fermée,
	deny ; écriture, deny sauf carte cliquée, non utilisée, besoin ouvert, outil et arguments identiques (un appel).
	Hors projet orchestré : lecture libre, écriture refusée (aucune carte possible). Autre outil : None."""
	if re.fullmatch(ENVOI_MATCHER, tool):
		refus = envoi_ask(tool)
		base = _base(payload)
		if not base or not tool.endswith(('slack_send_message', 'Gmail__send_message')):
			return refus
		try:
			load(state_file(base))
		except ValueError:  # état illisible : l'envoi demande
			return refus
		with tx(base) as cur:  # une autorisation par clic : la suivante redemande
			d = send_match(cur, tool, ti)
			if not d:
				return refus
			d['allowed'] = True
		return decision('allow', f"Brouillon {d['id']} validé par le clic de {nom()} (cible et texte identiques).")
	try:
		import metiers
		import pratiques
		cl = metiers.classer(tool, metiers.charger())
	except Exception as err:  # noqa: BLE001 : catalogue ou module introuvable, échec fermé
		return decision('deny', f'catalogue des connecteurs illisible ({type(err).__name__}) : {tool} refusé')
	if cl is None:
		return None
	c, outil, sens = cl
	cible = f"outil:{c['id']}:{outil}"
	base = _base(payload)
	if base is None:
		return None if sens == 'lecture' else decision('deny', f"Écriture par « {c['nom']} » hors d'un projet orchestré par l'agence : aucune carte possible.")
	try:
		st = load(state_file(base))
	except ValueError:
		return decision('deny', 'état de l’agence illisible : outil de connecteur refusé')
	pol = pratiques.charger(base, os.environ.get('HOME'), st.get('ponctuel'))
	if pol['erreur']:
		return decision('deny', f"politique refusée, outil de « {c['nom']} » refusé : {pol['erreur']}")
	v = pol['valeurs']
	if sens == 'lecture':
		return None if c['id'] in v['connecteurs.lecture'] else decision(
			'deny', f"Lecture fermée pour « {c['nom']} » : seul {nom()} l'ouvre (réglage « {pol_schema_nom('connecteurs.lecture')} »).")
	if outil not in c['ecriture']:
		return decision('deny', f"« {outil} » n'est pas une écriture déclarée de « {c['nom']} » : refusé, aucune carte possible.")
	if c['id'] not in v['connecteurs.ecriture']:
		return decision('deny', f"Écriture fermée pour « {c['nom']} » : seul {nom()} l'ouvre (réglage « {pol_schema_nom('connecteurs.ecriture')} »).")
	with tx(base) as cur:  # une carte, un appel : marquée utilisée dans la même transaction
		d = send_match(cur, tool, ti, cible)
		if d:
			d['allowed'] = True
	if not d:
		return decision('deny', f"Écriture par « {c['nom']} » sans carte validée : prépare la carte « agence draft new --cible {cible} "
		                        f"'<arguments JSON>' », {nom()} la valide d'un clic, puis refais exactement cet appel.")
	return decision('allow', f"Carte {d['id']} validée par le clic de {nom()} (outil et arguments identiques).")


def guard(payload, mode):
	"""Décision PreToolUse ou None. mode 'send' : garde_envoi ; 'pages' : pages du régisseur, fichiers écrits par la CLI,
	et refus à l'interlocuteur de ce qui lance (lance() : la sonde de l'appelant ne tourne que sur ces commandes, bornée
	à SONDE secondes ; en échec, elle laisse passer)."""
	tool = payload.get('tool_name') or ''
	ti = payload.get('tool_input') or {}
	if mode == 'send':
		return garde_envoi(payload, tool, ti)
	base = _base(payload)
	if base is None:
		return None
	try:
		st = load(state_file(base))
	except ValueError:  # état illisible : un lancement est averti, le reste passe
		return PLAFOND_AVERTI if tool == 'Bash' and demarre(ti.get('command') or '') else None
	port = st.get('port')
	local = re.compile(rf'(127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1\]):{port}\b') if port else None
	if tool == 'Bash':
		cmd = sans_texte(ti.get('command') or '')
		if local and local.search(cmd):
			return decision('deny', PAGE_DENY)
		if FETCH_RE.search(cmd) and 'agence url' in cmd:  # un autre port local n'est pas le régisseur (issue 214)
			return decision('deny', PAGE_DENY)
		if re.search(r'\bcate\s+browser\b', cmd):
			pages = [p for n in st['needs'] if n['status'] == 'open' and n['kind'] in ('draft', 'human') for p in n['panels']]
			pages += [st['panels'].get('suivi')] if st['panels'].get('suivi') else []
			if any(p and p in cmd for p in pages) or re.search(r'/(draft|ask)/', cmd):
				return decision('deny', PAGE_DENY)
		cmd = sans_message(cmd)  # le texte d'un rapport qui cite un fichier d'état n'est pas une écriture
		if ecrit(cmd, r'state\.json') and ('agence' in cmd or '.cate/tmp/agence' in (payload.get('cwd') or '')):
			return decision('deny', STATE_DENY)
		if PRATIQUES_RE.search(cmd) or (ecrit(cmd, r'pratiques\.json') and 'agence' in cmd):
			return decision('deny', PRATIQUES_DENY)
		if (ecrit(cmd, r'\b(backlog|decisions)\.json')
				and ('agence' in cmd or '.cate/tmp/agence' in (payload.get('cwd') or ''))):
			return decision('deny', BACKLOG_DENY)
		inter, setup = st['panels'].get('interlocuteur'), st['panels'].get('setup')
		if (inter and lance(cmd)) or (setup and (lance(cmd) or SETUP_RE.search(cmd))):
			me = caller_panel(SONDE)
			if inter and lance(cmd) and me == inter:
				return decision('deny', INTER_DENY)
			if setup and me == setup:
				return decision('deny', SETUP_DENY)
		return garde_plafond(st) if demarre(cmd) else None
	if tool == 'WebFetch' and local and local.search(ti.get('url') or ''):
		return decision('deny', PAGE_DENY)
	if tool in ('Write', 'Edit', 'MultiEdit') and (ti.get('file_path') or '').endswith('.cate/tmp/agence/state.json'):
		return decision('deny', STATE_DENY)
	if tool in ('Write', 'Edit', 'MultiEdit') and (ti.get('file_path') or '').endswith(POLITIQUES):
		return decision('deny', PRATIQUES_DENY)
	if tool in ('Write', 'Edit', 'MultiEdit') and (ti.get('file_path') or '').endswith(REGISTRES):
		return decision('deny', BACKLOG_DENY)
	return None


def diff_texte(ecarts, sources):
	"""Une ligne par écart, en mots simples : nom, valeur actuelle, valeur proposée, origine de la déduction (FR-005)."""
	return [f"- {nom} : {avant} → {apres} (source : {sources.get(cle, 'effet des autres réglages')})" for cle, nom, avant, apres in ecarts]


def jour():
	return datetime.now().date().isoformat()  # le jour local : la date de chaque ligne de la mémoire du setup


def base_de_carte(avant, ecarts):
	"""Valeurs « avant » que la proposition a lues (FR-018) : le preset et chaque clé qu'elle change."""
	return {cle: (avant['preset'] if cle == 'preset' else avant['valeurs'][cle]) for cle, *_ in ecarts}


def pratiques_proposer(a):
	"""Spec 015, FR-005 et FR-016 : valide la proposition de l'agent de setup comme `pratiques set` valide une valeur, montre le diff
	(réglages et mémoire) et pose la carte « Appliquer ces réglages ? » (« Noter ce contexte ? » sans réglage). Rien n'est écrit :
	seul le clic écrit, par le régisseur."""
	import pratiques  # voir politique()
	import setup
	require_cate()
	refuse_interlocuteur()
	texte = sys.stdin.read() if a.fichier == '-' else open(a.fichier).read()
	racine, home = root(), os.environ.get('HOME')
	ponctuel = load()['ponctuel']
	try:
		prop = setup.lire_proposition(texte)
		reglages = bool(prop['preset'] or prop['valeurs'])
		avant = pratiques.verifier(racine, home, ponctuel)
		apres = pratiques.appliquer(racine, home, prop['preset'], list(prop['valeurs'].items()), ponctuel=ponctuel) if reglages else avant
		memoire, illisible = setup.lire(racine)
		neuve = setup.fusionner(memoire, prop, jour())
	except setup.Invalide as err:
		raise Refus(f'proposition refusée, rien n\'est posé : {err}')
	except pratiques.Invalide as err:
		raise Refus(f'proposition refusée, rien n\'est posé : {err} ({err.phrase})')
	ecarts = pratiques.ecarts(avant, apres)
	noms = {cle: spec['nom'] for cle, spec in pratiques.schema()['cles'].items()}
	lignes = diff_texte(ecarts, prop['sources']) + setup.diff(memoire, neuve, noms)
	if not lignes:
		raise Refus('aucun écart avec les réglages effectifs ni avec la mémoire du setup : rien à proposer')
	entete = 'Appliquer ces réglages ?' if reglages else 'Noter ce contexte ?'
	avis = [f'À noter : {n}' for n in prop['notes']]
	if illisible:
		avis.append(f'la mémoire du setup illisible ({illisible}) sera mise de côté (setup.json.illisible), puis réécrite')
	with tx() as st:
		qid = poser_carte(st, '\n'.join([entete] + lignes + avis),
		                  [{'label': 'Appliquer' if reglages else 'Noter', 'detail': 'écrit les réglages de ce workspace' if reglages else 'écrit la mémoire du setup'},
		                   {'label': 'Refuser', 'detail': "rien n'est écrit"}],
		                  lambda q: [f'/setup/{q}/appliquer', ''], agent=a.frm, setup='pratiques', proposition=texte,
		                  base=base_de_carte(avant, ecarts))
	print('\n'.join(lignes + avis))
	print(qid)
	return 0


def cmd_pratiques(a):
	"""Politique de flux (spec 005). set, unset et preset écrivent le fichier du projet (--dev : celui du dev) après
	validation de la politique entière ; show, check et brief lisent. Politique refusée : code 2, rien d'écrit."""
	import pratiques  # voir politique()
	if a.action == 'propose':
		return pratiques_proposer(a)
	racine, home = root(), os.environ.get('HOME')
	try:
		if a.action == 'set':
			with tx() as st:  # la valeur choisie s'applique : sa valeur ponctuelle est retirée (spec 008 FR-010)
				v = pratiques.lire_valeur(a.valeur)
				print(f'écrit : {pratiques.regler(racine, home, a.cle, v, a.dev, st["ponctuel"])}')
				if quitter_ponctuel(st, pratiques.posees_par_preset(v) if a.cle == 'preset' else [a.cle]):
					st['pratiques'] = publier(politique(st=st))
		elif a.action == 'unset':
			with tx() as st:  # comme la route : une clé ponctuelle revient au réglage du workspace
				ecrit = retirer_reglage(pratiques, st, racine, home, a.cle, a.dev)
				print(f'écrit : {ecrit}' if ecrit else f'option ponctuelle retirée : {a.cle}')
				if not ecrit:
					st['pratiques'] = publier(politique(st=st))
		elif a.action == 'preset':
			with tx() as st:
				print(f'écrit : {pratiques.poser_preset(racine, home, a.nom, a.dev, a.remplacer, st["ponctuel"])}')
				if quitter_ponctuel(st, pratiques.posees_par_preset(a.nom)):
					st['pratiques'] = publier(politique(st=st))
		pol = pratiques.verifier(racine, home, load()['ponctuel'])  # show dit la source ponctuel (spec 008)
	except pratiques.Invalide as err:
		raise Env(f'pratiques : {err} ({err.phrase})')
	if a.action == 'show' and a.json:
		print(json.dumps(pol, ensure_ascii=False, indent=1))
	elif a.action == 'show':
		print(f"Pratiques : {pol['preset']} ({pol['sources']['preset']})")
		for k, v in pol['valeurs'].items():
			texte = ', '.join(v) if isinstance(v, list) else v if isinstance(v, str) else json.dumps(v)
			print(f"  {k:<22} {texte:<26} {pol['sources'][k]}")
	elif a.action == 'brief':
		print(pratiques.brief(pol, nom()))
	elif a.action == 'check':
		print(f"pratiques : valide, preset {pol['preset']} ({pol['sources']['preset']})")
	return 0


def cmd_guard(a):
	if a.mode == 'send':  # échec fermé : toute erreur rend ask (agence-hook rend aussi ask si ce processus échoue)
		try:
			payload = json.loads(sys.stdin.read())
			res = (guard(payload, 'send') or AUCUNE) if isinstance(payload, dict) else envoi_ask('?')
		except Exception as err:  # noqa: BLE001 : aucune exception ne doit laisser passer un envoi
			res = decision('ask', f'garde agence en échec ({type(err).__name__}) : envoi à confirmer')
		print(json.dumps(res, ensure_ascii=False))
		return 0
	try:
		payload = json.loads(sys.stdin.read() or '{}')
	except json.JSONDecodeError:
		return 0
	res = guard(payload, 'pages') if isinstance(payload, dict) else None
	if res:
		print(json.dumps(res, ensure_ascii=False))
	return 0


# ---------- gardes dans ~/.claude/settings.json (agence hooks) ----------
# Écrites seulement sur la commande de l'humain (ou de l'amorçage qu'il a collé) ; Cate ne lance jamais agence hooks.
# Texte figé : contracts/hooks.md de la spec 002, comparé par test_hooks.py à fixtures/settings/settings-attendu.json.

HOOK_MARQUE = 'agence-hook'  # une entrée agence se reconnaît à sa commande, rien d'autre n'est lu ni modifié
_HOOK_SH = 'sh -c \'f="$HOME/.cate/runtime/$(cat "$HOME/.cate/runtime/current" 2>/dev/null)/agence/agence-hook"; [ -x "$f" ] && exec "$f" %s\''
ASK_INTROUVABLE = "garde agence introuvable : envoi à confirmer"
ENVOI_MATCHER = 'mcp__.*(slack_send_message|slack_schedule_message|Gmail__(send_message|reply|forward))$'
HOOK_ENTREES = [  # contrat figé ; hook_entrees() y ajoute les serveurs des connecteurs déclarés (spec 012)
	{'matcher': ENVOI_MATCHER,
	 'hooks': [{'type': 'command', 'command': _HOOK_SH % ('send; printf %s "{\\"hookSpecificOutput\\":{\\"hookEventName\\":\\"PreToolUse\\",'
	                                                       '\\"permissionDecision\\":\\"ask\\",\\"permissionDecisionReason\\":\\"' + ASK_INTROUVABLE + '\\"}}"')}]},
	{'matcher': 'Bash|WebFetch|Write|Edit|MultiEdit',
	 'hooks': [{'type': 'command', 'command': _HOOK_SH % 'pages; exit 0'}]},
]


def hook_entrees():
	"""Entrées attendues : le contrat, plus une entrée send (échec fermé, comme l'envoi) dont le matcher couvre les serveurs
	MCP des connecteurs déclarés (FR-005) ; aucune de plus sans connecteur mcp ou si le catalogue est illisible."""
	import metiers
	try:
		srv = metiers.serveurs(metiers.charger())
	except metiers.Invalide:
		srv = []
	extra = [{'matcher': f"mcp__({'|'.join(srv)})__.*", 'hooks': json.loads(json.dumps(HOOK_ENTREES[0]['hooks']))}] if srv else []
	return json.loads(json.dumps(HOOK_ENTREES)) + extra


def settings_defaut():
	return os.path.join(os.path.expanduser('~'), '.claude', 'settings.json')


def _sans_doublon(paires):
	d = {}
	for k, v in paires:
		if k in d:
			raise ValueError(f'clé « {k} » en double')
		d[k] = v
	return d


def lire_settings(path):
	"""settings.json lu strictement : None si absent ; Env (code 2, rien écrit) si illisible ou de forme inattendue."""
	try:
		with open(path, encoding='utf-8-sig') as f:
			data = json.load(f, object_pairs_hook=_sans_doublon)
	except FileNotFoundError:
		return None
	except (OSError, UnicodeDecodeError, ValueError) as err:
		raise Env(f'{path} illisible, rien écrit (JSON strict attendu : ni commentaire ni virgule finale, clés uniques) : {err}')
	hooks = data.get('hooks', {}) if isinstance(data, dict) else None
	pre = hooks.get('PreToolUse', []) if isinstance(hooks, dict) else None
	if not isinstance(pre, list) or not all(isinstance(e, dict) and isinstance(e.get('hooks', []), list) for e in pre):
		raise Env(f'{path} : forme inattendue (objet, hooks objet, hooks.PreToolUse tableau d\'entrées), rien écrit')
	return data


def _est_agence(h):
	return isinstance(h, dict) and HOOK_MARQUE in str(h.get('command', ''))


def garde_statut(data):
	"""actif : les entrées attendues (hook_entrees) telles quelles et aucune autre commande agence-hook ; inactif : aucune ;
	partiel sinon (dont un serveur déclaré après l'installation)."""
	pre = ((data or {}).get('hooks') or {}).get('PreToolUse') or []
	agence_ = [h for e in pre for h in e.get('hooks', []) if _est_agence(h)]
	if not agence_:
		return 'inactif'
	attendues = hook_entrees()
	return 'actif' if all(e in pre for e in attendues) and len(agence_) == len(attendues) else 'partiel'


def sans_gardes(data):
	"""Copie sans les commandes agence-hook ; une entrée vidée par ce retrait part, puis PreToolUse et hooks s'ils sont vides."""
	data = json.loads(json.dumps(data))
	hooks = data.get('hooks')
	if not isinstance(hooks, dict) or 'PreToolUse' not in hooks:
		return data
	pre = []
	for e in hooks['PreToolUse']:
		garde_ = [h for h in e.get('hooks', []) if not _est_agence(h)]
		if len(garde_) != len(e.get('hooks', [])):
			if not garde_:
				continue
			e = dict(e, hooks=garde_)
		pre.append(e)
	if pre:
		hooks['PreToolUse'] = pre
	else:
		del hooks['PreToolUse']
		if not hooks:
			del data['hooks']
	return data


def ecrire_settings(path, data, avant):
	"""Écrit data dans la cible de path (lien résolu), atomiquement, mode conservé ; sauvegarde datée si le fichier existait.
	Refus (Env, rien écrit) si le fichier ou un dossier à écrire n'est pas inscriptible. Rend le chemin de la sauvegarde."""
	cible = os.path.realpath(path)
	dossier, lien_dossier = os.path.dirname(cible), os.path.dirname(os.path.abspath(path))
	existe = avant is not None
	if existe and not os.access(cible, os.W_OK):
		raise Env(f'{cible} non inscriptible, rien écrit')
	try:
		os.makedirs(dossier, exist_ok=True)
	except OSError as err:
		raise Env(f'{dossier} : création impossible, rien écrit ({err.strerror})')
	for d in {dossier, lien_dossier} if existe else {dossier}:
		if not os.access(d, os.W_OK):
			raise Env(f'{d} non inscriptible, rien écrit')
	mode = stat.S_IMODE(os.stat(cible).st_mode) if existe else 0o600
	sauvegarde = None
	if existe:  # à côté du chemin nommé (~/.claude), pas dans le dossier d'un lien
		base = os.path.join(lien_dossier, f"{os.path.basename(path)}.bak-agence-{time.strftime('%Y%m%d-%H%M%S')}")
		sauvegarde, i = base, 1
		while os.path.lexists(sauvegarde):
			sauvegarde, i = f'{base}-{i}', i + 1
		try:
			with open(cible, 'rb') as src, open(sauvegarde, 'xb') as dst:
				shutil.copyfileobj(src, dst)
				dst.flush()
				os.fsync(dst.fileno())
			os.chmod(sauvegarde, mode)
		except OSError as err:
			with contextlib.suppress(OSError):
				os.remove(sauvegarde)
			raise Env(f'sauvegarde {sauvegarde} impossible, rien écrit ({err.strerror})')
	fd, tmp = tempfile.mkstemp(dir=dossier, prefix='.tmp-settings-')
	try:
		with os.fdopen(fd, 'w', encoding='utf-8') as f:
			json.dump(data, f, ensure_ascii=False, indent=2)
			f.write('\n')
			f.flush()
			os.fsync(f.fileno())
		os.chmod(tmp, mode)
		os.replace(tmp, cible)
	except BaseException as err:
		with contextlib.suppress(OSError):
			os.remove(tmp)
		if isinstance(err, OSError):
			raise Env(f'{cible} : écriture impossible, rien écrit ({err.strerror})')
		raise
	return sauvegarde


def hooks_statut(path=None):
	"""Statut des gardes du HOME courant, sans exception : un settings.json illisible ne branche aucun garde (inactif)."""
	try:
		return garde_statut(lire_settings(path or settings_defaut()))
	except Env:
		return 'inactif'


def cmd_hooks(a):
	path = a.settings or settings_defaut()
	if a.action == 'status':
		try:
			statut, detail = garde_statut(lire_settings(path)), None
		except Env as err:
			statut, detail = 'inactif', str(err)
		out = {'settings': path, 'statut': statut, 'detail': detail}
		print(json.dumps(out, ensure_ascii=False) if a.json else f"{statut} ({path}{' : ' + detail if detail else ''})")
		return 0 if statut == 'actif' else 1
	avant = lire_settings(path)
	if a.action == 'install':
		apres = avant if garde_statut(avant) == 'actif' else sans_gardes(avant or {})
		if apres is not avant:
			apres.setdefault('hooks', {}).setdefault('PreToolUse', []).extend(hook_entrees())
	else:
		apres = None if avant is None else sans_gardes(avant)
	ecrit = apres != avant
	sauvegarde = ecrire_settings(path, apres, avant) if ecrit else None
	out = {'settings': path, 'statut': garde_statut(apres), 'ecrit': ecrit, 'sauvegarde': sauvegarde}
	print(json.dumps(out, ensure_ascii=False) if a.json else
	      f"{out['statut']} ({path}) : " + (f'écrit, sauvegarde {sauvegarde}' if sauvegarde else 'écrit' if ecrit else 'rien à changer'))
	return 0


def org_lire(texte=None):
	"""org.cjs sur la racine (texte None) ou sur un fichier candidat donné sur stdin : {ok, org, errors, preview...}."""
	bundle = os.path.join(ICI, 'org.cjs')
	if not os.path.isfile(bundle):
		raise Env('org.cjs absent (runtime installé ou npm run runtime:tarball)')
	node = os.path.join(ICI, '..', 'runtime', 'bin', 'node')
	code, out, err = RUN([node if os.path.isfile(node) else 'node', bundle, root()] + (['--stdin'] if texte is not None else []),
	                     input=texte)
	try:
		return json.loads(out)
	except ValueError:
		raise Env(f'org.cjs illisible : {(err or out).strip()}')


def org_apercu(r):
	"""Aperçu d'une orga valide : postes, liens, parcours d'une tâche type, coût estimé, défauts."""
	org, pv = r['org'], r['preview']
	lignes = [f"{len(org['roles'])} poste(s), {r['agents']} agent(s) vivants au plus"]
	for pid, p in org['roles'].items():
		lignes.append(f"  {pid} : {p['name']} ({p['model']}, {p['effort']}) ; outils {', '.join(p['tools'])} ; fini = {p['done']}")
	lignes.append('liens :' + ('' if org['links'] else ' aucun'))
	for l in org['links']:
		verif = f", vérifié par {l['verifiedBy']}" if l.get('verifiedBy') else ''
		lignes.append(f"  {l['from']} -> {l['to']}{verif} ; clic {CLICS[l['click']]}")
	lignes.append('parcours d\'une tâche : ' + ' > '.join('+'.join(w) for w in pv['path']['waves']))
	c = pv['cost']
	lignes.append(f"coût estimé : ~{c['tokens']} jetons, {c['peakAgents']} agent(s) en même temps, ~{c['memoryGb']} Go")
	lignes += [f"défaut : {d['message']}" for d in pv['defects']]
	return lignes


def cmd_setup(a):
	"""Spec 015, FR-012 : ouvre l'agent de setup (un par projet), avec la phrase s'il y en a une ; --fin le ferme ;
	--detecte pose une carte « Ajuster le setup ? » si le texte touche un réglage (FR-020), sans rien ouvrir.
	N'écrit aucune politique : l'agent propose, l'humain clique."""
	require_cate()
	if a.detecte is not None:
		return detecter(a.detecte)
	if a.fin:
		fermer_setup()
		print('setup fermé')
		return 0
	print(f"agent de setup {ouvrir_setup(None, a.phrase)}")
	return 0


def cmd_org(a):
	"""Orga du workspace : `.cate/org.json` validé par le contrat src/workspace/org (org.cjs), solo sans fichier. Invalide : refus, rien ne se lance.
	propose : valide un fichier écrit par un agent, montre l'aperçu et pose la carte ; save : écrit après le clic Enregistrer."""
	if a.sub == 'propose':
		return org_proposer(a)
	if a.sub == 'save':
		return org_enregistrer(a)
	r = org_lire()
	if not r.get('ok'):
		raise Refus('fichier d\'orga invalide, rien ne se lance :\n' + '\n'.join(f'  - {e}' for e in r['errors']))
	if a.json:
		return print(json.dumps(r, ensure_ascii=False, indent=1))
	org = r['org']
	print(f"orga : {'solo, aucun .cate/org.json' if r['source'] == 'solo' else r['source']} ; {r['agents']} agent(s) vivants au plus")
	print('postes :')
	for pid, p in org['roles'].items():
		print(f"  {pid} : {p['name']} ({p['model']}, {p['effort']}) ; outils {', '.join(p['tools'])} ; fini = {p['done']}")
	print('liens :' + ('' if org['links'] else ' aucun'))
	for l in org['links']:
		verif = f", vérifié par {l['verifiedBy']}" if l.get('verifiedBy') else ''
		print(f"  {l['from']} -> {l['to']}{verif} ; clic {CLICS[l['click']]}")


ORG_OUI, ORG_NON = 'Enregistrer', 'Refuser'


def org_proposer(a):
	"""Fichier d'orga écrit par un agent depuis la description de l'humain : jamais enregistré s'il échoue au contrat ;
	valide, il part sur une carte avec son aperçu, et seul le clic Enregistrer permet `agence org save`."""
	require_cate()
	refuse_interlocuteur()
	texte = sys.stdin.read() if a.fichier == '-' else open(a.fichier).read()
	r = org_lire(texte)
	if not r.get('ok'):
		raise Refus('orga proposée invalide, rien n\'est enregistré ; corrige ces points puis relance « agence org propose » :\n'
		            + '\n'.join(f'  - {e}' for e in r['errors']))
	import setup  # voir politique()
	apercu = org_apercu(r)
	try:  # l'avant : l'orga effective (solo sans fichier) ; invalide, rien à comparer
		actuelle = org_lire()
	except Env:
		actuelle = {}
	ecarts = setup.diff_orga(actuelle['org'] if actuelle.get('ok') else {}, r['org']) or ["- Orga : aucun écart avec l'orga actuelle"]
	ask = argparse.Namespace(interne=True, merge=None, frm=a.frm, unblocks=None, option=[f'{ORG_OUI}|écrit .cate/org.json', f'{ORG_NON}|rien n\'est écrit'],
	                         question='Enregistrer cette orga ?\n' + '\n'.join(ecarts + apercu))
	with io.StringIO() as buf, contextlib.redirect_stdout(buf):
		cmd_ask(ask)
		qid = buf.getvalue().strip()
	with tx() as st:
		find(st, 'questions', qid)['org'] = texte
	print('\n'.join(ecarts))
	print('aperçu :')
	print('\n'.join(apercu))
	print(qid)
	return 0


def org_enregistrer(a):
	"""Écrit .cate/org.json depuis la carte, seulement si l'humain a cliqué Enregistrer ; revalide avant d'écrire."""
	q = find(load(), 'questions', a.question)
	if not q.get('org'):
		raise Refus(f'{a.question} n\'est pas une carte d\'orga')
	if q['answer'] != ORG_OUI:
		raise Refus(f"{a.question} : réponse « {q['answer'] or 'aucune'} », il faut le clic « {ORG_OUI} » de l'humain ; rien n'est écrit")
	r = org_lire(q['org'])
	if not r.get('ok'):
		raise Refus('orga invalide, rien n\'est enregistré :\n' + '\n'.join(f'  - {e}' for e in r['errors']))
	chemin = os.path.join(root(), '.cate', 'org.json')
	os.makedirs(os.path.dirname(chemin), exist_ok=True)
	fd, tmp = tempfile.mkstemp(dir=os.path.dirname(chemin), prefix='tmp-org-')
	with os.fdopen(fd, 'w') as f:
		f.write(q['org'] if q['org'].endswith('\n') else q['org'] + '\n')
	os.replace(tmp, chemin)
	print(f'orga enregistrée : {chemin}')
	return 0


def cmd_url(a):
	st = load()
	if not st['port']:
		raise Refus('pas encore de page : agence boot')
	print(url(st, '/'))
	return 0


def cmd_preview(a):
	"""Aperçu d'un fichier que l'éditeur refuse (hors workspace) : page statique, URL file:// à ouvrir dans un panneau navigateur."""
	try:
		with open(a.fichier, encoding='utf-8') as f:
			texte = f.read()
	except OSError as err:
		raise Refus(f'lecture impossible : {err}')
	titre = html.escape(a.titre or os.path.basename(a.fichier))
	d = os.path.join(tempfile.gettempdir(), 'agence-preview')
	os.makedirs(d, exist_ok=True)
	out = os.path.join(d, hashlib.sha1(os.path.abspath(a.fichier).encode()).hexdigest()[:12] + '.html')
	with open(out, 'w', encoding='utf-8') as f:
		f.write('<!doctype html><meta charset="utf-8"><title>%s</title>'
		        '<body style="font:14px system-ui;max-width:780px;margin:24px auto;padding:0 20px">'
		        '<pre style="white-space:pre-wrap">%s</pre>' % (titre, html.escape(texte)))
	print('file://' + urllib.parse.quote(out))
	return 0


def entier(v):
	return type(v) is int  # ni un booléen, ni un flottant


def cmd_observe(a):
	"""Journal d'observation de l'humain (spec 003), en lecture seule : `cate observe list`, que le réglage
	cliObservationEnabled garde fermé. Par défaut le décompte et les types d'événements, jamais une adresse : un
	terminal Cate enregistre sa sortie (terminal-logs/), hors de la rétention de 14 jours et de « Tout effacer ».
	--refs écrit aussi chaque adresse et chaque identifiant, et le dit. N'écrit rien, ni journal ni état de l'agence.
	Un agent ne la lance pas : sa sortie irait à un modèle de langage, ce que le journal s'interdit."""
	require_cate()
	try:
		r = cate('observe', 'list', '--jours', a.jours, *(['--refs'] if a.refs else []))
	except Refus as err:
		if 'observation-read-disabled' in str(err):
			raise Refus(f'{err}\n  réglage : cliObservationEnabled (Cate, Réglages, CLI, Observation, Lecture), fermé par défaut')
		raise
	types, obs = (r.get('types'), r.get('observations')) if isinstance(r, dict) else (None, None)
	if not isinstance(types, list) or not entier(r.get('total')) or (a.refs and not isinstance(obs, list)):
		raise Refus('cate observe list : réponse illisible')
	bons = [t for t in types if isinstance(t, dict) and isinstance(t.get('kind'), str) and isinstance(t.get('panelType'), str) and entier(t.get('count'))]
	vues = r.get('illisibles')
	illisibles = vues if entier(vues) and vues > 0 else 0
	if a.refs:
		print(AVERTISSEMENT_REFS, file=sys.stderr)
	if a.json:
		# Une liste blanche : sans --refs, aucune adresse ne sort, même d'un runtime qui en enverrait.
		sortie = {k: r[k] for k in ('jours', 'total', 'illisibles') if k in r}
		sortie['types'] = [{k: t[k] for k in ('kind', 'panelType', 'count')} for t in bons]
		if a.refs:
			sortie['observations'] = obs
		print(json.dumps(sortie, ensure_ascii=False))
		return 0
	if a.refs:
		lignes = ['%s  %-14s %-8s %s' % (o['ts'], o['kind'], o['panelType'], o['ref']) for o in obs
		          if isinstance(o, dict) and all(isinstance(o.get(k), str) for k in ('ts', 'kind', 'panelType', 'ref'))]
		nombre, illisibles = len(lignes), illisibles + len(obs) - len(lignes)
	else:
		lignes = ['  %-14s %-9s %d' % (t['kind'], t['panelType'], t['count']) for t in bons]
		nombre, illisibles = r['total'], illisibles + len(types) - len(bons)
	portee = "aujourd'hui" if a.jours == 0 else "aujourd'hui et %s avant" % pluriel(a.jours, 'jour')
	total = '%s, %s' % (pluriel(nombre, 'observation'), portee)
	if illisibles:
		total += ', %s illisible%s ignorée%s' % (pluriel(illisibles, 'ligne'), 's' if illisibles > 1 else '', 's' if illisibles > 1 else '')
	print('\n'.join(lignes + [total] if a.refs else [total] + lignes))
	return 0


# ---------- CLI ----------

def version():
	"""Le build du runtime qui livre cette CLI (`<install>/BUILD`), `dev` hors install."""
	# Jamais d'echec a cause de BUILD : 200 octets au plus, decodage tolerant, % echappes pour argparse.
	try:
		with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, 'BUILD'), 'rb') as f:
			return f.read(200).decode('utf-8', 'replace').strip().replace('%', '%%') or 'dev'
	except (OSError, ValueError):
		return 'dev'


def parser():
	p = argparse.ArgumentParser(prog='agence', description=__doc__.split('\n\n')[0])
	p.add_argument('--version', action='version', version=version())
	sub = p.add_subparsers(dest='cmd', required=True)
	s = sub.add_parser('start')
	s.add_argument('--notify', action=argparse.BooleanOptionalAction, default=None,
	               help="ponctuel, jusqu'au prochain start : notification système quand une ligne attend l'humain (réglage durable : notifications.systeme)")
	s.add_argument('--max-agents', type=entier_positif, metavar='N',
	               help="ponctuel, jusqu'au prochain start : plafond d'agents vivants (réglage durable : agents.max, voir pratiques show ; les agents en attente de saisie comptent, l'orchestrateur et le régisseur non)")
	s.set_defaults(fn=cmd_start)
	b = sub.add_parser('boot')
	b.add_argument('--from', dest='frm')
	b.set_defaults(fn=cmd_boot)

	n = sub.add_parser('need')
	ns = n.add_subparsers(dest='action', required=True)
	add = ns.add_parser('add')
	add.add_argument('title')
	add.add_argument('--kind', default='task', choices=KINDS)
	add.add_argument('--ref')
	add.add_argument('--owner', default='agent', choices=('agent', 'humain'), help="humain : la ligne attend l'humain (agence nom)")
	add.add_argument('--blocking', action='store_true')
	add.add_argument('--unblocks')
	add.add_argument('--panel', action='append')
	add.add_argument('--from', dest='frm')
	add.add_argument('--done-when', help="conditions de fin séparées par une virgule : pr-merged:N, issue-closed:N, ci-green:N, "
	                 "tests-local, report (draft-sent:ID est interne) ; sans elle, une tâche reçoit celle de la politique (preuve)")
	add.add_argument('--issue', help="issue de la tâche (exigée si la politique dit issue : obligatoire)")
	add.add_argument('--acceptance')
	add.add_argument('--model', help="modèle voulu pour l'agent du besoin (id ou alias de l'agent CLI), que l'orchestrateur passe à cate agent start --model")
	add.add_argument('--effort', choices=EFFORTS, help="niveau d'effort voulu (Claude Code), passé à cate agent start --effort")
	pa = ns.add_parser('panel')
	pa.add_argument('id')
	pa.add_argument('panel_id')
	pr = ns.add_parser('pr', help='rattacher la PR N aux conditions de PR (pr-merged, ci-green) du besoin')
	pr.add_argument('id')
	pr.add_argument('num', type=int, metavar='N')
	for name in ('done', 'drop'):
		x = ns.add_parser(name)
		x.add_argument('id')
		x.add_argument('--evidence')
		x.add_argument('--close', action='store_true', help="fermer aussi ses panneaux (agent en attente de saisie : --discard ; en plein tour ou éditeur non enregistré : reste) et proposer de supprimer ses worktrees mergés")
	ns.add_parser('jeter', help="carte « Jeter » : au clic, PR fermée sans merge, worktrees propres du besoin retirés (un worktree non commité est gardé), fiche remise "
	              'en discussion ; la branche reste').add_argument('id')
	lg = ns.add_parser('log')
	lg.add_argument('id')
	lg.add_argument('text', metavar='décision')
	ns.add_parser('show').add_argument('id')
	li = ns.add_parser('list')
	li.add_argument('--open', action='store_true')
	n.set_defaults(fn=cmd_need)

	fi = sub.add_parser('fiche', help="backlog de fiches (spec 010) : discussion <-> prête par la CLI ; lancée, faite, abandonnée au clic")
	fis = fi.add_subparsers(dest='action', required=True)
	fa = fis.add_parser('add')
	fa.add_argument('titre')
	fe = fis.add_parser('edit')
	fe.add_argument('id')
	fe.add_argument('--titre', dest='titre_opt')
	for x in (fa, fe):
		x.add_argument('--type', help='bug, idee, retour, audit ou tache')
		x.add_argument('--preuve', help='forme de --done-when (agence need add)')
		x.add_argument('--priorite', help='P1, P2 ou P3')
		x.add_argument('--fichier', action='append', help='chemin ou dossier probable, relatif (répétable ; edit : remplace la liste)')
		x.add_argument('--dependance', action='append', help='id de fiche (répétable)')
		x.add_argument('--remplace', action='append', help='id de fiche que celle-ci rend caduque (répétable) : elle ne passe plus prête')
		x.add_argument('--doublon-de', action='append', help="id de fiche d'origine (répétable) : celle-ci ne passe plus prête")
		x.add_argument('--vision', help='point de la vision servi (couche ou FR de la spec 009)')
		x.add_argument('--modele')
		x.add_argument('--decision', action='append', help='id de décision liée (répétable)')
	fe.add_argument('--retire-dependance', action='append', help='id de fiche à retirer des dépendances (répétable)')
	fet = fis.add_parser('etat')
	fet.add_argument('id')
	fet.add_argument('etat', help='discussion ou prête')
	fn = fis.add_parser('note')
	fn.add_argument('id')
	fn.add_argument('texte')
	fl = fis.add_parser('list')
	fl.add_argument('--etat')
	fis.add_parser('show').add_argument('id')
	fis.add_parser('brief', help="texte fixe de la fiche pour l'orchestrateur, décisions actives liées comprises").add_argument('id')
	fis.add_parser('plan', help='vagues sans fichier commun, dépendances et plafond ; chaque attente nommée').add_argument('ids', nargs='+')
	for x in fis.choices.values():
		x.add_argument('--json', action='store_true')
	fi.set_defaults(fn=cmd_fiche)
	de = sub.add_parser('decision', help="registre de décisions (spec 010) : add les propose ; active, rejetée, révoquée au clic")
	des = de.add_subparsers(dest='action', required=True)
	da = des.add_parser('add')
	da.add_argument('objet')
	da.add_argument('--pourquoi', required=True)
	da.add_argument('--alternative', action='append', help='alternative écartée (répétable)')
	da.add_argument('--invalide', action='append', help="ce qu'elle invalide (répétable) ; D<n> actif : révoqué au clic Valider")
	da.add_argument('--structurante', action='store_true')
	des.add_parser('list').add_argument('--active', action='store_true')
	des.add_parser('show').add_argument('id')
	des.add_parser('export', help='écrit docs/decisions.md du dépôt git courant (ou --out) : décisions actives triées '
	               'par date, à commiter par une PR de docs').add_argument('--out', help='fichier à écrire à la place')
	for x in des.choices.values():
		x.add_argument('--json', action='store_true')
	de.set_defaults(fn=cmd_decision)
	le = sub.add_parser('lentille', help="lentille (spec 010, lot 8) : brief d'angle sur une fiche seule, ou --carte ; un agent seulement au clic")
	le.add_argument('id')
	lg_ = le.add_mutually_exclusive_group(required=True)
	lg_.add_argument('--nom', help='nom dans lentilles.json (celui du projet, à côté de sa politique, remplace la liste livrée)')
	lg_.add_argument('--hasard', action='store_true', help='tirée dans lentilles.json')
	lg_.add_argument('--carte', action='store_true', help="pose une carte « Éclairer » : l'humain clique, l'orchestrateur lance")
	le.add_argument('--json', action='store_true')
	le.set_defaults(fn=cmd_lentille)

	d = sub.add_parser('draft')
	ds = d.add_subparsers(dest='action', required=True)
	new = ds.add_parser('new')
	new.add_argument('texte', help='texte, ou - pour stdin')
	new.add_argument('--cible', required=True)
	new.add_argument('--titre')
	new.add_argument('--unblocks')
	new.add_argument('--from', dest='frm')
	ed = ds.add_parser('edit')
	ed.add_argument('id')
	ed.add_argument('texte', help='nouveau texte, ou - pour stdin')
	ed.add_argument('--titre')
	for name in ('show', 'drop'):
		ds.add_parser(name).add_argument('id')
	se = ds.add_parser('sent')
	se.add_argument('id')
	se.add_argument('--evidence', required=True)
	d.set_defaults(fn=cmd_draft)

	q = sub.add_parser('ask')
	q.add_argument('question')
	q.add_argument('--option', action='append')
	q.add_argument('--merge')
	q.add_argument('--unblocks')
	q.add_argument('--from', dest='frm')
	q.set_defaults(fn=cmd_ask)

	rp = sub.add_parser('report', help="rapport de fin : le régisseur le vérifie (SHA, push, worktree propre) et ne réveille l'orchestrateur que sur un écart")
	rp.add_argument('id', metavar='BESOIN')
	rp.add_argument('--statut', required=True, help='ok, bloque ou ecart')
	rp.add_argument('--sha', required=True, help="HEAD du worktree, commité")
	rp.add_argument('--pousse', required=True, help='oui ou non : le SHA est sur la branche distante')
	rp.add_argument('--preuve', required=True, help='commande + résultat')
	rp.add_argument('--non-verifie', dest='non_verifie')
	rp.add_argument('--fichiers', help='fichiers modifiés, séparés par une virgule')
	rp.set_defaults(fn=cmd_report)

	w = sub.add_parser('watch')
	w.add_argument('--interval', type=int, default=30)
	w.add_argument('--token-stdin', action='store_true', help='jeton des formulaires lu sur stdin ; arrêt à la fin de stdin')
	w.set_defaults(fn=cmd_watch)
	d = sub.add_parser('doctor', help="peut-on relancer Cate sans rien perdre ? (lecture seule ; 0 oui, 1 non)")
	d.add_argument('--relance', action='store_true', help='contrôle de relance (sans option, même résultat)')
	d.add_argument('--prerequis', action='store_true', help="prérequis de l'orchestrateur, une ligne par point avec la commande qui règle (0 tout ok, 1 un point bloquant manque)")
	d.add_argument('--json', action='store_true', help='avec --prerequis : sortie JSON')
	d.add_argument('--hors-cate', action='store_true', help="avec --prerequis : hors d'un terminal Cate (amorçage), les points de Cate sortent en info")
	d.set_defaults(fn=cmd_doctor)
	cn = sub.add_parser('connecteur', help="connecteurs du métier actif (spec 012) : accès, secret (présence, jamais la valeur), droits")
	cn.add_argument('action', choices=('check',))
	cn.add_argument('--json', action='store_true')
	cn.set_defaults(fn=cmd_connecteur)
	g = sub.add_parser('guard', help='hook PreToolUse (JSON sur stdin)')
	g.add_argument('--mode', choices=('send', 'pages'), required=True,
	               help='send : envois Slack et Gmail, ask sauf brouillon cliqué identique ; pages : pages du régisseur et state.json')
	g.set_defaults(fn=cmd_guard)
	h = sub.add_parser('hooks', help='gardes agence dans ~/.claude/settings.json (sur commande de l\'humain ; Cate ne la lance jamais)')
	h.add_argument('action', choices=('install', 'uninstall', 'status'))
	h.add_argument('--settings', help='fichier à lire ou écrire (défaut : ~/.claude/settings.json)')
	h.add_argument('--json', action='store_true')
	h.set_defaults(fn=cmd_hooks)
	v = sub.add_parser('preview', help="aperçu d'un fichier hors workspace : imprime une URL file://")
	v.add_argument('fichier')
	v.add_argument('titre', nargs='?')
	v.set_defaults(fn=cmd_preview)
	ob = sub.add_parser('observe', help="journal d'observation de l'humain, en lecture seule (jamais lu par un agent)")
	obs = ob.add_subparsers(dest='action', required=True)
	ol = obs.add_parser('list', help="le décompte des observations des derniers jours par type d'événement, sans adresse ni identifiant (--refs : une ligne chacune)")
	ol.add_argument('--jours', type=jours_valides, default=JOURS_JOURNAL, metavar='N', help=f"aujourd'hui et N jours avant (0 à {JOURS_JOURNAL}, défaut {JOURS_JOURNAL})")
	ol.add_argument('--refs', action='store_true', help="écrit aussi chaque adresse et chaque identifiant, une ligne par observation ; un terminal Cate enregistre sa sortie (terminal-logs/), hors de la rétention de 14 jours et de « Tout effacer »")
	ol.add_argument('--json', action='store_true', help='la réponse de cate observe list (le décompte ; avec --refs, les observations aussi)')
	ob.set_defaults(fn=cmd_observe)
	dc = sub.add_parser('declencheurs', help="déclencheurs des commandes qui améliorent le processus (spec 004) : à blanc, rien ne part")
	dcs = dc.add_subparsers(dest='action', required=True)
	db = dcs.add_parser('bilan', help="par commande : décisions, réussites, échecs, gain médian et seuil à réviser, d'après le journal du projet (lecture seule, sans identifiant de panneau)")
	db.add_argument('--jours', type=jours_bilan, default=JOURS_BILAN, metavar='N', help=f"aujourd'hui et N jours avant (1 à {JOURS_JOURNAL_DECL}, défaut {JOURS_BILAN})")
	db.add_argument('--json', action='store_true', help='le bilan en JSON')
	dc.set_defaults(fn=cmd_declencheurs)
	pr = sub.add_parser('pratiques', help="politique de flux du dev (spec 005) : show, check et brief lisent ; set, unset et preset sont à l'humain")
	prs = pr.add_subparsers(dest='action', required=True)
	prs.add_parser('show', help='valeurs effectives et leur source (défaut, dev, projet)').add_argument('--json', action='store_true')
	prs.add_parser('check', help='valide les deux fichiers, sans rien écrire')
	prs.add_parser('brief', help='bloc de pratiques à coller dans un brief : invariants, puis les exigences actives')
	x = prs.add_parser('propose', help="valide la proposition de l'agent de setup (fichier ou -), montre le diff, pose la carte Appliquer ou Refuser (spec 015)")
	x.add_argument('fichier')
	x.add_argument('--from', dest='frm')
	for action, args in (('set', ('cle', 'valeur')), ('unset', ('cle',)), ('preset', ('nom',))):
		x = prs.add_parser(action, help=f'{action} dans le fichier du projet (--dev : ~/.config/agence/pratiques.json)')
		for arg in args:
			x.add_argument(arg, help='JSON (4, null, ["ci-verte"]) ou texte' if arg == 'valeur' else None)
		x.add_argument('--dev', action='store_true')
		if action == 'preset':
			x.add_argument('--remplacer', action='store_true', help='le fichier ne garde que le preset')
	pr.set_defaults(fn=cmd_pratiques)
	sub.add_parser('url').set_defaults(fn=cmd_url)
	org = sub.add_parser('org', help="orga du workspace (.cate/org.json, solo sans fichier) : postes, liens, « fini »")
	org.add_argument('--json', action='store_true')
	orgs = org.add_subparsers(dest='sub')
	op = orgs.add_parser('propose', help="valide l'orga qu'un agent a écrite depuis la description (fichier ou -), montre l'aperçu, pose la carte")
	op.add_argument('fichier')
	op.add_argument('--from', dest='frm')
	orgs.add_parser('save', help="écrit .cate/org.json après le clic Enregistrer de la carte").add_argument('question')
	org.set_defaults(fn=cmd_org)
	st_ = sub.add_parser('setup', help="ouvre l'agent de setup (spec 015) : un par projet, avec la phrase éventuelle ; --fin ferme sa conversation. N'écrit rien")
	st_.add_argument('phrase', nargs='?', help="ce qui change, en une phrase (« mets le plafond à 2 »)")
	st_.add_argument('--fin', action='store_true', help="ferme l'agent de setup (fin de la conversation)")
	st_.add_argument('--detecte', metavar='TEXTE', help="une remarque qui touche un réglage, l'orga ou l'usage de l'espace : pose une carte « Ajuster le setup ? » (rien ne s'ouvre sans clic)")
	st_.set_defaults(fn=cmd_setup)
	sub.add_parser('nom', help="nom de l'humain et sa source").set_defaults(fn=lambda a: print('%s (%s)' % nom_source()))
	return p


def main(argv=None):
	a = parser().parse_args(argv)
	try:
		return a.fn(a) or 0
	except (Refus, Env) as err:
		print(f'agence : {err}', file=sys.stderr)
		return err.code


if __name__ == '__main__':
	sys.exit(main())
