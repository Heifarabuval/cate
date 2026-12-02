#!/usr/bin/env python3
"""#n34 : `agence report` et le régisseur. Un rapport conforme ne réveille pas l'orchestrateur (ligne au journal, gestes
mécaniques des liens de `agence org`) ; un écart, un blocage ou un besoin prêt à clore donnent un seul message court.
`cate`, `git` et l'orga sont simulés (FakeRun) ; état en dossier temporaire et faux HOME (Base de test_agence)."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agence  # noqa: E402
from test_agence import Base  # noqa: E402

SHA = 'a' * 40
ROLE = {'mission': 'faire', 'model': 'sonnet', 'effort': 'medium', 'done': 'PR ouverte'}


def org(links, agents=4, **roles):
	roles = roles or {k: {'name': k.title(), 'tools': ['read', 'edit', 'bash'], **ROLE} for k in ('impl', 'verif', 'qa')}
	roles = {**roles, 'lecteur': {'name': 'Lecteur', 'tools': ['read'], **ROLE}}
	return {'ok': True, 'agents': agents, 'source': '.cate/org.json', 'org': {'roles': roles, 'links': links}}


SUIVI = [{'from': 'impl', 'to': 'verif', 'verifiedBy': 'verif', 'click': 'never'}]


class Rapport(Base):
	def setUp(self):
		super().setUp()
		self.booted()  # orchestrateur o1, régisseur r1
		self.wt = os.path.join(self.tmp, '.cate', 'worktrees', 'n1-impl')
		with agence.tx() as st:
			n, _ = agence.add_need(st, 'task', 'Réduire les jetons', acceptance='tests verts', panels=['a1'])
			n['launched'] = ['a1']
		self.rows = [{'panelId': 'o1', 'title': 'Agence', 'type': 'agence'}, {'panelId': 'a1', 'title': '#n1 impl', 'type': 'terminal'}]
		self.agents = []
		self.run.reply(['git', '-C', self.tmp, 'worktree', 'list'],
		               f'worktree {self.tmp}\nHEAD a\nbranch refs/heads/main\n\nworktree {self.wt}\nHEAD b\nbranch refs/heads/feat/x\n')
		self.run.reply(['git', 'rev-parse', '--show-toplevel'], self.wt + '\n')
		self.run.reply(['cate', 'panel', 'title'], {'panelId': 'a1'})
		self.git()

	def git(self, connu=True, tete=SHA, pousse=True, propre=True):
		"""Réponses de git dans le worktree : une réponse par commande, code explicite (FakeRun rend 0 par défaut)."""
		wt = ['git', '-C', self.wt]
		self.run.reply(wt + ['rev-parse', '--verify'], SHA + '\n' if connu else '', code=0 if connu else 1)
		self.run.reply(wt + ['rev-parse', 'HEAD'], tete + '\n')
		self.run.reply(wt + ['rev-parse', '--abbrev-ref'], 'feat/x\n')
		self.run.reply(wt + ['merge-base', '--is-ancestor'], code=0 if pousse else 1)
		self.run.reply(wt + ['status', '--porcelain'], '' if propre else ' M a.py\n')

	def rapporte(self, *extra, statut='ok', pousse='oui', sha=SHA):
		self.run.reply(['cate', 'panel', 'list'], self.rows)
		code, out = self.cli('report', 'n1', '--statut', statut, '--sha', sha, '--pousse', pousse,
		                     '--preuve', 'npm test : 12 verts', *extra)
		self.assertEqual(code, 0, out)

	def un_tour(self, orga=None):
		self.run.reply(['cate', 'panel', 'list'], self.rows)
		self.run.reply(['cate', 'agent', 'list'], self.agents)
		with mock.patch.object(agence, 'org_lire', return_value=orga or org(SUIVI)) as lu:
			agence.un_tour()
		return lu

	def envois(self):
		return [c[-2] for c in self.run.ran('cate', 'agent', 'send')]  # avant --json

	def journal(self):
		return [j['text'] for j in agence.find(self.state(), 'needs', 'n1').get('journal', [])]

	def lancements(self):
		return self.run.ran('cate', 'agent', 'start')

	# ---- la CLI ----

	def test_report_inscrit_le_rapport_sans_rien_envoyer(self):
		self.rapporte('--non-verifie', 'rien', '--fichiers', 'a.py,b.py')
		r, = self.state()['rapports']
		self.assertEqual((r['need'], r['statut'], r['sha'], r['pousse'], r['panel'], r['cwd']), ('n1', 'ok', SHA, 'oui', 'a1', self.wt))
		self.assertEqual((r['fichiers'], r['nonVerifie']), (['a.py', 'b.py'], 'rien'))
		self.assertEqual(self.envois(), [])

	def test_report_refuse_un_champ_hors_forme(self):
		for argv in (['--statut', 'fini'], ['--pousse', 'peut-etre'], ['--sha', 'zzz'], ['--preuve', '  ']):
			base = {'--statut': 'ok', '--sha': SHA, '--pousse': 'oui', '--preuve': 'x'}
			base.update(dict([argv]))
			code, _ = self.cli('report', 'n1', *[m for kv in base.items() for m in kv])
			self.assertEqual(code, 1, argv)
		self.assertEqual(self.state()['rapports'], [])

	def test_report_refuse_un_besoin_inconnu_ou_clos(self):
		self.assertEqual(self.cli('report', 'n99', '--statut', 'ok', '--sha', SHA, '--pousse', 'oui', '--preuve', 'x')[0], 1)
		self.assertEqual(self.cli('need', 'done', 'n1', '--evidence', 'x')[0], 0)
		self.assertEqual(self.cli('report', 'n1', '--statut', 'ok', '--sha', SHA, '--pousse', 'oui', '--preuve', 'x')[0], 1)

	def test_report_refuse_sans_regisseur(self):
		with agence.tx() as st:
			st['port'] = None
		self.assertEqual(self.cli('report', 'n1', '--statut', 'ok', '--sha', SHA, '--pousse', 'oui', '--preuve', 'x')[0], 1)

	# ---- rapport conforme : le régisseur seul ----

	def test_conforme_avec_poste_suivant_aucun_message_et_une_ligne_au_journal(self):
		self.rapporte()
		self.un_tour()
		self.assertEqual(self.envois(), [])
		self.assertTrue(any('rapport conforme' in t and SHA[:7] in t for t in self.journal()), self.journal())
		self.assertEqual(self.state()['rapports'], [])

	def test_conforme_en_bout_de_chaine_un_seul_message_pret_a_clore(self):
		self.rapporte()
		self.un_tour(org([]))
		msgs = self.envois()
		self.assertEqual(len(msgs), 1)
		self.assertIn('prêt à clore', msgs[0])
		self.assertIn('n1', msgs[0])
		self.assertNotIn('npm test', msgs[0])  # jamais le rapport brut
		self.rapporte()  # un second rapport conforme du même besoin : pas de second message
		self.un_tour(org([]))
		self.assertEqual(len(self.envois()), 1)

	def test_conforme_rattache_le_panneau_du_rapporteur_au_besoin(self):
		with agence.tx() as st:
			agence.find(st, 'needs', 'n1')['panels'] = []
		self.rapporte()
		self.un_tour(org([]))
		self.assertEqual(agence.find(self.state(), 'needs', 'n1')['panels'], ['a1'])

	def test_pousse_non_est_conforme_sans_controle_de_la_branche_distante(self):
		self.git(pousse=False)
		self.rapporte(pousse='non')
		self.un_tour(org([]))
		self.assertTrue(any('rapport conforme' in t for t in self.journal()))
		self.assertIn('prêt à clore', self.envois()[0])

	# ---- écarts : un seul message court, avec le motif ----

	def ecart(self, motif):
		self.un_tour()
		msgs = self.envois()
		self.assertEqual(len(msgs), 1, msgs)
		self.assertIn('écart', msgs[0])
		self.assertIn(motif, msgs[0])
		self.assertLess(len(msgs[0]), 300)
		self.assertEqual(self.lancements(), [])  # un écart ne lance rien
		self.assertTrue(any(motif in t for t in self.journal()))

	def test_sha_inconnu(self):
		self.git(connu=False)
		self.rapporte()
		self.ecart('SHA inconnu')

	def test_sha_qui_n_est_pas_la_tete_du_worktree(self):
		self.git(tete='b' * 40)
		self.rapporte()
		self.ecart('HEAD')

	def test_non_pousse(self):
		self.git(pousse=False)
		self.rapporte()
		self.ecart('non poussé')

	def test_worktree_sale(self):
		self.git(propre=False)
		self.rapporte()
		self.ecart('worktree sale')

	def test_cwd_hors_des_worktrees_du_besoin(self):
		self.run.reply(['git', 'rev-parse', '--show-toplevel'], '/ailleurs\n')
		self.rapporte()
		self.ecart('hors')

	def test_statut_bloque_ou_ecart_previent_l_orchestrateur_avec_la_preuve(self):
		for statut in ('bloque', 'ecart'):
			self.run.calls.clear()
			self.rapporte(statut=statut)
			self.un_tour()
			msgs = self.envois()
			self.assertEqual(len(msgs), 1, statut)
			self.assertIn(statut, msgs[0])
			self.assertEqual(self.lancements(), [])

	def test_un_rapport_traite_ne_repart_pas_au_tour_suivant(self):
		self.git(connu=False)
		self.rapporte()
		self.un_tour()
		self.un_tour()
		self.assertEqual(len(self.envois()), 1)

	# ---- gestes mécaniques ----

	def test_lien_from_to_lance_le_poste_suivant_une_seule_fois(self):
		self.rapporte()
		self.un_tour()
		start, = self.lancements()
		self.assertEqual(start[start.index('--relation') + 1], 'trigger')
		self.assertEqual(start[start.index('--title') + 1], '#n1 verif')
		self.assertEqual(start[start.index('--link-from') + 1], 'o1')
		self.assertEqual(start[start.index('--new-worktree') + 1], 'n1-verif')
		self.assertEqual((start[start.index('--model') + 1], start[start.index('--effort') + 1]), ('sonnet', 'medium'))
		brief = start[-2].removeprefix('Lis en entier ').removesuffix(' et exécute-le.')
		with open(brief, encoding='utf-8') as f:
			texte = f.read()
		for mot in ('#n1', 'tests verts', 'agence report n1', SHA[:7], 'npm test : 12 verts'):
			self.assertIn(mot, texte)
		self.rapporte()  # même poste, même besoin : jamais relancé
		self.un_tour()
		self.assertEqual(len(self.lancements()), 1)

	def test_poste_lance_est_rattache_et_relie_au_verificateur(self):
		self.run.reply(['cate', 'agent', 'start'], {'panelId': 'v1'})
		self.rapporte()
		self.un_tour()
		n = agence.find(self.state(), 'needs', 'n1')
		self.assertIn('v1', n['panels'])
		self.assertIn('v1', n['launched'])
		self.assertEqual(n['postes'], ['verif'])
		self.assertIn(['cate', 'panel', 'link', 'a1', 'v1', '--kind', 'verify', '--json'], [c for c, _ in self.run.calls])
		self.assertTrue(any('verif' in t and 'lancé' in t for t in self.journal()))
		self.assertEqual(self.envois(), [])

	def test_verificateur_deja_present_est_seulement_relie(self):
		self.rows.append({'panelId': 'v1', 'title': '#n1 verif', 'type': 'terminal'})
		with agence.tx() as st:
			agence.find(st, 'needs', 'n1')['panels'].append('v1')
		self.rapporte()
		self.un_tour(org([{'from': 'impl', 'to': 'qa', 'verifiedBy': 'verif', 'click': 'never'}]))
		self.assertEqual(len(self.lancements()), 1)  # qa, que verif vérifie : verif existe déjà, il est seulement relié
		self.assertIn(['cate', 'panel', 'link', 'a1', 'v1', '--kind', 'verify', '--json'], [c for c, _ in self.run.calls])

	def test_poste_en_lecture_seule_n_a_pas_de_worktree(self):
		self.rapporte()
		self.un_tour(org([{'from': 'impl', 'to': 'lecteur', 'click': 'never'}]))
		start, = self.lancements()
		self.assertNotIn('--new-worktree', start)

	def test_lien_a_clic_ne_lance_rien_et_le_dit_a_l_orchestrateur(self):
		self.rapporte()
		self.un_tour(org([{'from': 'impl', 'to': 'verif', 'click': 'after'}]))
		self.assertEqual(self.lancements(), [])
		msgs = self.envois()
		self.assertEqual(len(msgs), 1)
		self.assertIn('verif', msgs[0])
		self.assertIn('clic', msgs[0])

	def test_lien_a_clic_ou_plafond_non_joue_un_seul_message_par_besoin(self):
		suite = org([{'from': 'impl', 'to': 'verif', 'click': 'after'}])
		self.rapporte()
		self.un_tour(suite)
		self.rapporte()
		self.un_tour(suite)
		self.assertEqual(len(self.envois()), 1)

	def test_plafond_atteint_ne_lance_rien_et_le_dit(self):
		self.agents = [{'panelId': f'x{i}', 'state': 'running'} for i in range(4)]
		self.rapporte()
		self.un_tour()
		self.assertEqual(self.lancements(), [])
		self.assertIn('plafond', self.envois()[0])

	def test_orga_illisible_ne_lance_rien_et_ne_tue_pas_le_regisseur(self):
		self.rapporte()
		self.run.reply(['cate', 'panel', 'list'], self.rows)
		self.run.reply(['cate', 'agent', 'list'], [])
		with mock.patch.object(agence, 'org_lire', side_effect=agence.Env('org.cjs absent')):
			agence.un_tour()
		self.assertEqual(self.lancements(), [])
		self.assertIn('orga', self.envois()[0])

	def test_role_inconnu_de_l_orga_ne_lance_rien(self):
		self.rapporte()
		self.un_tour(org([{'from': 'autre', 'to': 'verif', 'click': 'never'}]))
		self.assertEqual(self.lancements(), [])

	def test_lancement_refuse_ou_expire_n_est_jamais_rejoue(self):
		self.run.reply(['cate', 'agent', 'start'], code=1, err='no answer within 90000 ms')
		self.rapporte()
		self.un_tour()
		self.assertEqual(len(self.envois()), 1)
		self.assertIn('verif', self.envois()[0])
		self.rapporte()  # le poste est déjà marqué lancé : ni nouvel essai ni nouveau message
		self.un_tour()
		self.assertEqual(len(self.lancements()), 1)
		self.assertEqual(len(self.envois()), 1)

	def test_option_modele_refusee_relance_sans_elle_une_fois(self):
		simule = agence.RUN

		def run(cmd, input=None, timeout=None):
			if cmd[:3] == ['cate', 'agent', 'start'] and '--model' in cmd:
				self.run.calls.append((cmd, input))
				return 1, '', '--model: this agent has no model option'
			return simule(cmd, input, timeout)

		agence.RUN = run  # tearDown rétablit l'original
		self.rapporte()
		self.un_tour()
		avec, sans = self.lancements()
		self.assertIn('--model', avec)
		self.assertNotIn('--model', sans)
		self.assertTrue(any('modèle non appliqué' in t for t in self.journal()))

	def test_pret_a_clore_attend_qu_aucun_agent_du_besoin_ne_tourne(self):
		self.rows.append({'panelId': 'b1', 'title': '#n1 autre', 'type': 'terminal'})
		with agence.tx() as st:
			agence.find(st, 'needs', 'n1')['panels'].append('b1')
		self.agents = [{'panelId': 'b1', 'state': 'running'}]
		self.rapporte()
		self.un_tour(org([]))
		self.assertEqual(self.envois(), [])  # b1 tourne encore
		self.un_tour(org([]))
		self.assertEqual(self.envois(), [])
		self.agents = [{'panelId': 'b1', 'state': 'finished'}]
		self.un_tour(org([]))
		prets = lambda: [m for m in self.envois() if 'prêt à clore' in m]  # b1 n'a pas rapporté : son « a fini » part aussi
		self.assertEqual(len(prets()), 1)
		self.un_tour(org([]))
		self.assertEqual(len(prets()), 1)

	def test_le_rapporteur_encore_en_tour_retarde_le_pret_a_clore(self):
		self.agents = [{'panelId': 'a1', 'state': 'running'}]
		self.rapporte()
		self.un_tour(org([]))
		self.assertEqual(self.envois(), [])
		self.agents = [{'panelId': 'a1', 'state': 'finished'}]
		self.un_tour(org([]))
		self.assertEqual(len([m for m in self.envois() if 'prêt à clore' in m]), 1)

	def test_un_ecart_apres_un_conforme_annule_le_pret_a_clore(self):
		for statut in ('ecart', 'bloque'):
			with self.subTest(statut):
				self.agents = [{'panelId': 'a1', 'state': 'running'}]
				self.rapporte()
				self.un_tour(org([]))  # conforme : prêt, mais a1 tourne encore
				self.rapporte(statut=statut)
				self.un_tour(org([]))
				self.agents = [{'panelId': 'a1', 'state': 'finished'}]
				self.un_tour(org([]))
				self.assertEqual([m for m in self.envois() if 'prêt à clore' in m], [])

	def test_etat_ecrit_avec_rapportes_en_liste_reste_lisible(self):
		with agence.tx() as st:
			agence.find(st, 'needs', 'n1')['rapportes'] = ['a1']  # forme du premier commit
		self.agents = [{'panelId': 'a1', 'state': 'finished', 'title': '#n1 impl'}]
		self.un_tour(org([]))
		self.assertEqual([m for m in self.envois() if 'a fini' in m], [])
		self.rapporte()
		self.un_tour(org([]))
		self.un_tour(org([]))
		self.assertEqual(agence.find(self.state(), 'needs', 'n1')['rapportes'], {'a1': 'repos'})

	# ---- le réveil par « agent fini » ----

	def test_un_agent_relance_apres_son_rapport_reveille_a_son_fini(self):
		self.rapporte()
		for etat in ('running', 'finished', 'running'):  # encore en tour au rapport, puis au repos, puis relancé
			self.agents = [{'panelId': 'a1', 'state': etat, 'title': '#n1 impl'}]
			self.un_tour(org([]))
			self.assertEqual([m for m in self.envois() if 'a fini' in m], [], etat)
		self.agents = [{'panelId': 'a1', 'state': 'finished', 'title': '#n1 impl'}]
		self.un_tour(org([]))
		self.assertEqual(len([m for m in self.envois() if 'a fini' in m]), 1)

	def test_un_agent_qui_a_rapporte_ne_reveille_pas_l_orchestrateur(self):
		self.agents = [{'panelId': 'a1', 'state': 'finished', 'title': '#n1 impl'}]
		self.rapporte()
		self.un_tour(org([]))
		self.assertEqual([m for m in self.envois() if 'a fini' in m], [])

	def test_un_agent_fini_sans_rapport_reveille_comme_avant(self):
		self.agents = [{'panelId': 'a1', 'state': 'finished', 'title': '#n1 impl'}]
		self.un_tour()
		self.assertEqual(len([m for m in self.envois() if 'a fini' in m]), 1)


class SkillOrchestrateur(unittest.TestCase):
	def test_la_fin_du_brief_est_agence_report_et_le_texte_libre_n_est_plus_le_chemin_normal(self):
		with open(os.path.join(os.path.dirname(os.path.dirname(HERE)), 'skills', 'orchestrateur', 'SKILL.md'), encoding='utf-8') as f:
			skill = f.read()
		fin = next(l for l in skill.splitlines() if l.startswith('Fin :'))
		self.assertIn('agence report <besoin> --statut', fin)
		self.assertNotIn('cate agent send', fin)
		self.assertNotIn('rapport de 15 lignes', skill)


if __name__ == '__main__':
    unittest.main()
