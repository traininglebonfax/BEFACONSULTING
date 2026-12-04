# Etat du projet — a reprendre ici

## PHASE 4 (04/12/2026) : retours des testeurs — roles / droits d'acces + plan de financement — FAIT, tests verts
Demande : plan de financement + interface administrateur (vues, droits). Decisions utilisateur du 04/12 :
plan = tableau EMPLOIS / RESSOURCES du projet ; l'analyste ne voit que ses dossiers + ceux assignes ;
le DO saisit par dossier honoraires (= chiffre d'affaires du tableau de bord) + montant encaisse.

Roles (`befa/utilisateurs.py`, `befa/acces.py`, `backend/auth.py`) :
- Analyste : saisie et imports ; NE genere / n'exporte rien (BP, courriers, autres documents, plan,
  telechargement des versions, export .json) sauf autorisation d'export donnee POUR UN DOSSIER par DO ou DG.
- Directeur des operations : generation + export, livrables (`POST /dossiers/{id}/livrables`), tableau de bord,
  honoraires / encaisse par dossier, assignation des analystes et autorisations d'export, cree les comptes ANALYSTE.
- Direction generale : idem + seule a creer / modifier les comptes DO et DG. Il reste toujours un DG actif.
- Comptes individuels (PBKDF2, `donnees/utilisateurs.json`), session = cookie HttpOnly signe (`donnees/.cle_session`),
  invalidee si compte desactive / role ou mot de passe change ; 5 echecs de connexion en 5 min -> 429.
- Premier compte DG : depuis .env (BEFA_DG_IDENTIFIANT / BEFA_DG_MOT_DE_PASSE, ou ancien BEFA_UTILISATEUR /
  BEFA_MOT_DE_PASSE) sinon formulaire « premier compte » de `web/connexion.html` (une seule fois).
- Droits par dossier : `donnees/dossiers/<id>/acces.json` (proprietaire, analystes, export, honoraires, encaisse).
  Dossiers anterieurs (sans acces.json) : visibles de la direction seulement, qui peut les assigner.
- Controles COTE SERVEUR sur toutes les routes (404 si dossier non visible, 403 si export non autorise) ;
  fichiers generes telechargeables par leur auteur et la direction ; ancien outil Excel reserve a la direction.
- `web/admin.html` reecrit : onglets Tableau de bord (CA, encaisse, dossiers, documents generes par type, par
  membre, detail par dossier, filtre annee), Dossiers et acces, Utilisateurs, Banques, Modeles.
  `web/index.html` : utilisateur + deconnexion, boutons de generation masques (carte « reservé ») sans droit,
  carte Livrables (direction), lien `/?dossier=<id>` (bouton « Ouvrir » de l'administration),
  stockage local par utilisateur (`befa_dossier_v1_<id>`).
- Tests : `tests/conftest.py` DESACTIVE l'authentification pour les tests historiques (BEFA_AUTH_DESACTIVEE_TESTS=1,
  a ne JAMAIS definir en production) ; `tests/test_befa_acces.py` (21 tests) la reactive.

Plan de financement (`befa/emplois_ressources.py`) : nouvelle etape 7 « Plan de financement » du formulaire.
Proposition depuis les donnees financieres (investissements, BFR annee 1, apports, prets hors spot), lignes
modifiables (categories : investissements, frais d'etablissement, BFR, autres / apport, comptes courants,
subventions, emprunt, credit-bail, autres). Totaux, parts, structure (fonds propres / endettement / subventions),
ecart et commentaire calcules par le programme ; desequilibre signale, jamais corrige. Repris dans le BP
(3e partie, apres le budget) ; generation autonome Word + PDF + Excel (formules) : routes
`/api/befa/plan-financement/{proposer,calculer,generer}`. Exemple COREAL : 8 emplois, 3 ressources, equilibre.

Document modele par type « Autres documents » (demande du 04/12) : Administration -> Modeles -> Modifier ->
« Document modele pour l'IA » (Word, PDF meme scanne, texte, image ; 20 Mo ; un fichier par type, stocke dans
`donnees/modeles_exemples/<id>/`, routes `POST/GET/DELETE /api/befa/admin/modeles/{id}/exemple`, direction seulement).
`autres_documents.preparer` joint le fichier (via `extraction.blocs_document`) avec la consigne : imiter structure,
clauses et style, ne reprendre AUCUNE donnee du modele ; resultat `inspire_de` (badge dans le formulaire).
Modifier le type conserve le modele ; supprimer le type supprime le fichier ; « Retablir la liste d'origine » perd
le lien (fichiers orphelins sans effet). Tests : 3 de plus (130 verts).

Verifie : 127 tests verts (13 echecs = LibreOffice absent du poste, outil Excel phase 1, inchanges) ; scenario HTTP
reel (DG -> DO -> analyste, refus puis autorisation d'export, plan genere, tableau de bord).
NON verifie : rendu des pages dans un navigateur (aucun navigateur pilotable dans la session du 04/12) -> a tester.


## PHASE 3 (19/11/2026) : constitution intelligente du dossier de financement — FAIT, tests verts
Cahier des charges colle par l'utilisateur le 19/11 (profils StartUP / PME-ETI-GE, extraction documentaire,
plan O'IVOIRE, courriers bancaires, autres documents). Cles internes INCHANGEES (`nouveau_projet` = StartUP,
`entreprise_existante` = PME ; ETI, GE ; alias `startup` / `pme_eti_ge` acceptes) -> anciens dossiers .json lisibles.
Regle d'or maintenue : chiffres calcules par le programme ; l'IA extrait (recopie) et redige.

Nouveaux modules (`befa/`) :
- `secteurs.py` : 24 secteurs + sous-secteurs + reperes (indicateurs, risques) injectes dans recherche et redaction.
- `extraction.py` : RCCM (obligatoire) + statuts -> identite / dirigeants / associes (parts, %), provenance par champ,
  `informations_absentes`, controles programme (somme des %, apports vs capital) ; CE et plan de tresorerie
  (PDF, Excel, image, Word, CSV) -> tableau par periode + controles (totaux, soldes) + `proposition_projection`.
  `reparer_pdf` : le RCCM fourni commence par un BOM (refuse avant) -> corrige.
- `partenaires.py` : Excel clients / fournisseurs SANS IA (synonymes d'en-tetes, apostrophes/accents ignores),
  parts calculees (base = CA du dernier exercice si connu), doublons, depassement 100 %, dependance > 30 %.
  Modele vierge : `GET /api/befa/partenaires/modele`.
- `ouverture.py` : bilan d'ouverture PREVISIONNEL startup, equilibre par construction (besoin non couvert ->
  tresorerie passive + alerte), presente comme estimation dans le document.
- `liasse.py` : `lire_liasse_fichier` (PDF/Excel/image) + `fusionner` (3 exercices ; colonne N prioritaire ;
  alerte exercices non consecutifs ou liasses d'entreprises differentes). `historique.lignes_evolution` (TCAM).
- `referentiels.py` : banques (28, denominations seules, `a_verifier`) et modeles (30 documents A-E), JSON dans
  `donnees/` (BEFA_DONNEES), initialises depuis `data/referentiels/`. Page `web/admin.html`.
- `courriers.py` : 1 courrier par banque (texte programme, modifiable), papier a en-tete Word (gabarit) / image
  (pleine page en arriere-plan ou bandeau) / PDF (converti en image par LibreOffice) / a defaut logo + coordonnees
  + mentions legales ; Word + PDF + ZIP. Gabarit Word sans police explicite -> Arial (accents mal rendus sinon).
- `autres_documents.py` : redaction IA (JSON impose, « [A completer : ...] », mention juridique) + tableaux
  calcules (echeancier, budget, plan de financement, tresorerie).
- `stockage.py` : `donnees/dossiers/<id>/` (dossier.json, sources/ + extraction, documents/<version>/) ; rien
  n'est ecrase ; identifiants controles. `visuel.py` : logo / en-tete (data URL).
- `backend/befa_api_v3.py` (routes, cf. docstring) ; `backend/securite.py` : HTTP Basic si BEFA_MOT_DE_PASSE
  (+ BEFA_UTILISATEUR, defaut « befa ») ; pages HTML en no-cache.
- `document.py` : plan O'IVOIRE pour les DEUX profils (pages de partie, a) b) c), sommaire 4 niveaux, SWOT en
  tableau axes/elements/impacts, caracteristiques du besoin, mode operatoire, source secondaire, evolution
  3 exercices, annexes paysage CE / tresorerie importes + echeancier, logo client en page de garde).
  `redaction.py` : 18 sections ; `ANCIENNES_CLES` garde exploitables les redactions COREAL deja enregistrees.
- Formulaire `web/index.html` reecrit (memes 8 etapes) ; sauvegarde serveur automatique + liste des dossiers ;
  historique des versions ; resultats de generation conserves a l'ecran.

Tests : 131 verts dont 36 nouveaux (`tests/test_befa_evolution.py`). Essais REELS (API) le 19/11 :
- RCCM LEBONFAX reel : 19 s, aucun champ invente (NCC, associes absents listes ; mandataire exclu).
- CE + plan de tresorerie (annexes O'IVOIRE p.26-27) : 24 s ; le programme a detecte 2 erreurs DU MODELE
  (« Autres reparations » total 600 000 au lieu de 300 000 ; total DECAISSEMENTS faux).
- Liasses ETTS 2025 + ouverture COREAL lues en parallele depuis le navigateur (~50 s), controles OK.
- Contrat de maintenance (IA) : 21 articles, 25 informations « a completer », 7 pages.
- Chrome : scenarios StartUP (aucune saisie Entreprise -> BP 16 p.) et PME (RCCM, Excel, logo, liasses, CE,
  tresorerie, BP 19 p., 3 courriers + ZIP, contrat, versions), zero erreur console.

Reste a faire / a valider par BEFA :
- Completer adresses / destinataires des banques (administration) : non inventes.
- Faire relire les modeles de documents juridiques par un juriste ; mise en page des courriers et du BP.
- Statuts reels non disponibles pour un essai reel d'extraction des associes (teste en simule).
- Pas de chiffrement des fichiers sur disque ni de comptes utilisateurs individuels (mot de passe unique) :
  en production, HTTPS (proxy inverse) + sauvegarde du dossier `donnees/`.
- Commit : a faire sur demande de l'utilisateur.


## PHASE 2 (nov. 2026) : personnalisation BEFA Consulting — Business Plan PDF

Objectif valide avec l'utilisateur le 14/11/2026 : produire un Business Plan **PDF** au format du cabinet BEFA
(modeles dans `Model Business Plan/`), a partir d'un formulaire + fichiers importes. Deux variantes :
- `nouveau_projet` (modele COREAL FOOD, bilan d'ouverture) ;
- `entreprise_existante` (modele dossier de credit O'IVOIRE, analyse bilan N / N-1).

Decisions actees :
- Google Trends : le personnel BEFA exporte lui-meme les CSV depuis trends.google.com (multiTimeline, geoMap,
  relatedQueries) et les depose sur la page. Pas de pytrends / SerpApi. Facultatif.
- Chiffres : toujours calcules par le moteur Python `befa/` (jamais par l'IA). L'IA redige le texte et peut
  chercher des statistiques sectorielles sur le web **avec sources fiables citees** (accord utilisateur).
- Charte : logo repris du site (`assets/branding/logo_befa.png`), couleurs du logo : orange `#F27F24`, gris `#9F999B`.
  Pied de page des modeles : "Réalisé par Bureau d'Etudes Financières et d'Assistance-Consulting — Page N".
- PDF : document Word genere puis converti par LibreOffice (deja requis) -> le consultant recoit aussi le .docx.

Lots :
1. **Moteur financier BEFA — FAIT** (`befa/prets.py`, `befa/projection.py`, `befa/historique.py`,
   `tests/test_befa_finance.py`, 16 tests). Reproduit au franc pres le compte d'exploitation 6 ans, le ratio
   de couverture et le plan de financement (annee 0/1) de COREAL, et l'analyse bilan + CR 2025/2024 d'O'IVOIRE.
   Echeanciers : annuites constantes, differe total (interets capitalises) / partiel, in fine (spot), periodicites.
   Constat : les modeles BEFA contiennent des incoherences (VA 2027-2029 d'O'IVOIRE fausse ; frais financiers
   COREAL non reproductibles depuis les conditions de pret annoncees) -> le moteur les evite par construction.
2. **Import des liasses SYSCOHADA — FAIT** (`befa/liasse.py`, `befa/ia.py`, route `POST /api/befa/liasse`
   dans `backend/befa_api.py`, `tests/test_befa_liasse.py`, 9 tests). pypdf repere les pages utiles (ident.,
   bilan actif, passif, CR) -> Claude (`claude-opus-5-5`, JSON impose, repli serveur `fallbacks: "default"`)
   recopie chaque ligne par code REF -> conversion DETERMINISTE + controles contre les totaux imprimes
   (AZ, BK, BZ, CP, DZ, XB, XC, XD, XE, XI) ; convention de signe des charges deduite de XC.
   Teste en reel sur ETTS 2025 et bilan d'ouverture COREAL 2024 (zero ecart, ~35 s par liasse) ; ces lectures
   reelles sont les fixtures `tests/fixtures/liasse_*.json`. La "note_ia" (remarque libre) n'est PAS une alerte :
   elle s'est deja trompee une fois (CP ETTS juge faux a tort). Alerte BEFA : "Autres dettes" (DM) > 20 % du
   bilan -> suggerer un reclassement en compte courant d'associes (capitaux propres), jamais d'office.
   uvicorn --reload se fige sous Windows/Python 3.14 (2 fois) : `--reload` retire de `lancer_local.bat` ;
   apres une modif de code, REDEMARRER le serveur (sinon les nouvelles routes repondent 405).
3. **Google Trends — FAIT** (`befa/trends.py`, `befa/graphiques.py`, route `POST /api/befa/trends`,
   `tests/test_befa_trends.py`, 11 tests). Lit multiTimeline / geoMap / relatedQueries / relatedEntities,
   FR ou EN, `,` ou `;`, UTF-8 / UTF-16 / cp1252, "<1". Calcule sans IA : tendance (1re vs derniere annee,
   seuil +/-15 %), pente, pic, saisonnalite (>= 2 ans), variation recente, fiabilite (> 10 % de zeros =
   faible volume). `faits()` = phrases chiffrees pour l'IA / le PDF ; `source()` et `AVERTISSEMENT` (indice
   relatif, pas un volume). Fixture REELLE : `tests/fixtures/trends_multiTimeline_huile_de_palme.csv`
   (export utilisateur : baisse -48 %, 14 % de zeros, pic 22/10/2023, mars/mai/fevrier forts).
   Graphiques matplotlib : palette categorielle validee (script dataviz) #E8711A,#1F6FB2,#3A8A4A,#8E4FA6,#B8860B.
4. **Redaction — FAIT, essai reel complet a refaire** (`befa/dossier.py`, `befa/commentaires.py`,
   `befa/redaction.py`, route `POST /api/befa/redaction`, `tests/test_befa_redaction.py`, 13 tests).
   - `DossierBEFA` = modele de toutes les saisies (2 variantes) ; exemple complet : `data/befa_exemple_coreal.json`.
   - Commentaires des tableaux financiers ecrits par le PROGRAMME (`commentaires.py`, style BEFA, "16,08 milliards
     FCFA", "en année 1" / "en 2026") : CE, financement, plan, couverture ; bilan + CR historiques (O'IVOIRE).
   - Recherche web : outil `web_search_20250305` VOLONTAIREMENT (la variante 20260209 a filtrage dynamique ne
     renvoie aucune citation dans le texte -> controle des sources impossible). Pas de `user_location` (CI refuse,
     erreur 400). Fragments cites regroupes en phrases ; affirmation sans citation = ecartee ; extraits conserves.
     Essai reel : 48 faits / 32 sources en 66 s (fixture `redaction_coreal_recherche.json`).
   - Redaction : JSON impose (sections par cle + SWOT), effort high ; renvois [Sx] valides, inconnus retires ;
     tout nombre absent des donnees fournies -> alerte consultant (`verifier_chiffres`, tolerance 0,6 %).
     Fixture reelle `redaction_coreal_brut.json` (10 sections, 12 risques, SWOT) = redaction faite SANS faits
     sources (1er essai) : zero chiffre invente detecte.
   - Correction moteur : le capital du credit spot n'entre plus dans le service de la dette (DSCR).
   - **A FAIRE** : credit API epuise le 14/11/2026 pendant l'essai reel -> relancer `rediger()` complet sur
     l'exemple COREAL (recherche + redaction avec renvois [Sx]) une fois le compte recharge.
5. **Document Word + PDF — FAIT** (`befa/document.py`, `befa/pdf.py`, routes `POST /api/befa/generer`
   (multipart : `dossier` JSON, `redaction` JSON facultative, `fichiers_trends`) et
   `GET /api/befa/telecharger/{job}/{pdf|docx}`, `tests/test_befa_document.py`, 5 tests).
   - python-docx -> LibreOffice (profil temporaire isole par conversion). Structure COREAL (8 parties) /
     O'IVOIRE (4 parties) ; page de garde + logo + contacts BEFA ; pied "Réalisé par Bureau d'Études
     Financières et d'Assistance-Consulting — Page N" ; tableaux orange, zeros en "–" ; graphiques ;
     renvois [Sx] -> appels de note [n] + page "Sources" ; sections IA absentes -> encart "À compléter".
   - Sommaire en 2-3 passes (LibreOffice ne pagine pas un sommaire Word) : 1re passe avec "§§" pour
     reperer les pages du sommaire, puis reperage des titres dans le PDF (pypdf). Teste titre par titre.
   - Pieges regles : largeurs de colonnes = grille du tableau (`_grille`, sinon LibreOffice les ignore) ;
     police du theme Word retiree des styles de titres (sinon Calibri au lieu d'Arial).
   - Exemples : `python -m scripts.generer_exemple_befa` -> `sorties/` (ignore par git) ;
     `data/befa_exemple_oivoire.json` (entreprise existante). COREAL : 20 pages en ~13 s.
   - Dockerfile : ajout de `libreoffice-writer` (conversion Word -> PDF).
6. **Formulaire web — FAIT** (`web/index.html` = page d'accueil ; ancien outil Excel deplace en
   `web/excel.html`). Routes ajoutees : `GET /api/befa/exemples/{coreal|oivoire}`, `POST /api/befa/projection`
   (apercu instantane, repond toujours 200 avec `erreurs`), montage `/assets`. `tests/test_befa_web.py` (4 tests).
   - 8 etapes : type, entreprise, projet, documents comptables (import liasse + validation chiffres + case
     "verifie"), Google Trends, donnees financieres (apercu recalcule a la saisie), redaction IA (lancement,
     relecture/correction des sections et du SWOT, sources), generation PDF + Word.
   - Etat dans localStorage (`befa_dossier_v1`, try/catch) + enregistrer/ouvrir un dossier .json (inclut la
     redaction `_redaction` et les CSV Trends `_trends_csv`) ; les cles `_...` ne sont jamais envoyees au serveur.
   - TESTE DANS CHROME (14/11/2026) : exemple COREAL, saisie -> apercu recalcule, generation 16 pages depuis le
     navigateur, relecture redaction persistee, message clair "credit API epuise", zero erreur console.
   - Non teste en reel faute de credit API : import de liasse et redaction depuis l'interface (routes testees).

## Essai reel complet — FAIT (14/11/2026, apres rechargement du credit API)
Par les routes du serveur (memes appels que le formulaire), exemple COREAL, resultats dans `sorties/essai_reel/` :
liasse ETTS 40 s (controles OK) ; Trends 0,3 s ; redaction 206 s (10 sections, 46 faits sources, 33 sources
citees, 92 renvois [Sx], ZERO chiffre non verifie) ; generation 11 s (23 pages, sommaire complet).
Renvois controles par echantillon : chiffres du texte = faits de la source citee. Correction : titres de
sources encodes en URL ("G%C3%B4h") decodes.

Wikipedia exclue de la recherche web a la demande de l'utilisateur (`blocked_domains` de `OUTIL_RECHERCHE`,
befa/redaction.py ; verifie par un appel reel : parametre accepte par la variante 20250305). Pour exclure
d'autres sites, ajouter leur domaine a cette liste.

## Environnement de test / verification avant demo client (17/11/2026)
Projet recopie sur un nouveau poste : Python 3.14 et LibreOffice absents, venv casse. Reinstalle :
Python 3.12.10 (= Dockerfile) et LibreOffice 26.8.3 via winget, venv recree (ancien conserve en
`.venv_ancien/`, supprimable). Les SDK utilisent desormais `httpx2` (et non `httpx`).
- `verifier_demo.bat` (ou `python -m scripts.verifier_demo`) : environnement, cle API (appel test),
  serveur reel, pages + exemples + apercu + Trends, PDF/Word COREAL et O'IVOIRE SANS IA (~1 min).
- `verifier_demo.bat --ia` : + import liasse ETTS + redaction IA avec recherche web + PDF final (~5 min, credit API).
- Sorties a relire : `sorties/verification_demo/`. Resultat 17/11 : 20/20 OK, 95 tests verts.

## Reste a faire (phase 2)
- Faire valider par BEFA la mise en page du PDF (`sorties/essai_reel/Business_Plan_COREAL_essai_reel.pdf`).
- Faire valider par BEFA la mise en page du PDF (exemples dans `sorties/` via `python -m scripts.generer_exemple_befa`).
- Commit des phases 1 (modifs non commitees anterieures) et 2 : a faire sur demande de l'utilisateur.

---

## PHASE 1 (archive) — classeur Excel

Derniere session de la phase 1 : Lots 1, 2, 3 et 4 termines et testes (Lot 4 teste avec un vrai appel API Anthropic).

## Fait et valide
- **Lot 1** : gabarit restructure (`model/Business_Plan_Template.xlsx`), moteur `engine/`, tests verts.
- **Lot 2** : backend FastAPI, frontend fidele a la maquette, teste de bout en bout dans un vrai navigateur.
- **Lot 3** : apercu par feuille avant telechargement (`POST /api/preview`, `GET /api/download/{job_id}`, onglets frontend). Verification visuelle navigateur reel toujours a refaire (extension Chrome non connectee dans cette session, cf. section suivante) — la chaine complete a ete verifiee via requetes HTTP directes.
- **Lot 4** : generation IA des textes narratifs.
  - `engine/ai_text.py` : appelle l'API Anthropic (`claude-opus-5` par defaut, `ANTHROPIC_MODEL` pour surcharger) pour generer `description_activite` et `justification_croissance` a partir des donnees du formulaire (secteur, produits, profil de croissance). Leve `AiTextError` si la cle API est absente ou l'appel echoue — jamais bloquant.
  - `engine/generator.py::attach_ai_comments` : attache ces textes en **commentaires de cellule** openpyxl sur `1_HYPOTHESES!A1` (description) et `1_HYPOTHESES!A30` (justification) — decision actee avec l'utilisateur : zero modification du gabarit, aucune formule ni valeur touchee. Appele APRES le recalcul LibreOffice (les commentaires ne survivraient pas forcement a un recalcul anterieur).
  - `backend/app.py::_generate_and_recalc` : orchestre generation -> recalcul -> appel IA (best-effort) -> attache commentaires. Utilise par `/api/preview` (retourne aussi `ai_texts`/`ai_warning` dans la reponse JSON) et par `/api/generate` (Lot 2, conserve pour compatibilite).
  - `web/index.html` : affiche un encart "Genere par l'IA" avec les deux textes au-dessus des onglets d'apercu, ou un avertissement ambre si l'IA est indisponible (le Business Plan reste genere dans tous les cas).
  - `.env` (ignore par git) porte `ANTHROPIC_API_KEY`, charge via `python-dotenv` au demarrage du backend (`backend/app.py`).
  - 5 nouveaux tests (`tests/test_ai_text.py`) : erreur claire sans cle API, parsing de la reponse IA, attache des commentaires sans alterer les valeurs/formules. 25 tests verts au total (`pytest tests/`). Teste aussi en conditions reelles avec une cle API valide (appel HTTP direct + verification du fichier telecharge).
  - Suggestions de valeurs par defaut sectorielles (role optionnel du cahier des charges Section2) : **implementees**, limitees au cout variable unitaire par produit (l'exemple donne dans le cahier des charges : "taux de marge courant pour un secteur donne").
    - Champ "Cout variable unitaire" du formulaire desormais optionnel : laisse vide, il n'est pas envoye au backend (`cout_variable_unitaire: None`).
    - `engine/ai_text.py::suggest_variable_costs` : appelle Claude avec secteur + prix de vente des produits concernes, retourne {index: valeur_suggeree}. Appele AVANT `projet.validate()` dans `backend/app.py::_generate_and_recalc` ; si l'IA echoue, erreur 422 claire invitant a saisir la valeur manuellement (aucune valeur financiere n'est jamais inventee silencieusement).
    - `engine/generator.py::attach_cost_suggestion_comments` : commentaire de cellule sur `1_HYPOTHESES!B{35+i}` (meme mecanisme que les textes narratifs).
    - `engine/preview.py` : nouveau parametre `ai_suggested_cells` sur `workbook_to_preview`/`sheet_to_html` - badge violet "✦ IA" distinct du badge vert existant (texte narratif), cf. cahier des charges "badge distinct de pré-rempli fixe et de saisi par l'utilisateur".
    - `web/index.html` : 4e badge de legende "Suggéré par l'IA" (violet) ; panneau `ai-note` liste les couts suggeres avec invitation a resaisir le champ et regenerer si besoin (garantit "reste modifiable").
    - Teste en conditions reelles (cle API valide) : suggestion generee, ecrite dans le fichier telecharge, commentaire present.

## Rappel process (a ne jamais oublier)
**L'utilisateur genere une cle Anthropic valable 24h.** A chaque fois qu'il demande de lancer l'application pour un test, lui rappeler de mettre a jour `ANTHROPIC_API_KEY` dans `.env` avant de demarrer le serveur.

## A faire au prochain lot
- **Verification visuelle navigateur reel** du Lot 3 (onglets, mise en forme) : toujours pas faite, extension Chrome non connectee lors des dernieres sessions.
- Envisager de couvrir `_generate_and_recalc` avec un test end-to-end backend (actuellement teste manuellement via HTTP, pas dans `tests/`).
- Les 4 lots du cahier des charges sont maintenant tous implementes. Prochaine etape a definir avec l'utilisateur (durcissement, deploiement, ou nouvelles fonctionnalites hors perimetre initial).

## Pour reprendre
Dire "continue" suffit — ce fichier et le code deja commite donnent tout le contexte necessaire. Ne pas oublier le rappel sur la cle API ci-dessus des qu'un lancement de serveur est demande.
