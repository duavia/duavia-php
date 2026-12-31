import {aiIntegration} from './aiIntegration'

export const ai={
  ...aiIntegration,
  aiSuggest:['Suggest with AI','Propune cu AI','KI-Vorschlag','Suggestion par IA','Sugerir con IA','Suggerisci con IA'],
  aiTitle:['AI · New object','AI · Obiect nou','KI · Neues Objekt','IA · Nouvel objet','IA · Nuevo objeto','IA · Nuovo oggetto'],
  aiDescription:[
    'Describe the object you need','Descrie obiectul de care ai nevoie','Beschreiben Sie das gewünschte Objekt',
    'Décrivez l’objet souhaité','Describe el objeto que necesitas','Descrivi l’oggetto che ti serve'
  ],
  aiExample:[
    'A customer profile with name, email address and city.',
    'Un profil de client cu nume, adresă de e-mail și oraș.',
    'Ein Kundenprofil mit Name, E-Mail-Adresse und Stadt.',
    'Un profil client avec le nom, l’adresse e-mail et la ville.',
    'Un perfil de cliente con nombre, correo electrónico y ciudad.',
    'Un profilo cliente con nome, indirizzo email e città.'
  ],
  aiManual:[
    'Choose tables manually','Alege manual tabelele','Tabellen manuell auswählen',
    'Choisir les tables manuellement','Elegir las tablas manualmente','Scegli le tabelle manualmente'
  ],
  aiKey:['AI connection','Conexiune AI','KI-Verbindung','Connexion IA','Conexión de IA','Connessione IA'],
  aiKeyLabel:['API key','Cheie API','API-Schlüssel','Clé API','Clave API','Chiave API'],
  aiReplace:['Replace key','Înlocuiește cheia','Schlüssel ersetzen','Remplacer la clé','Sustituir clave','Sostituisci chiave'],
  aiConnect:['Connect','Conectează','Verbinden','Connecter','Conectar','Connetti'],
  aiDisconnect:['Disconnect','Deconectează','Trennen','Déconnecter','Desconectar','Disconnetti'],
  aiForget:['Remove this AI connection?','Elimini această conexiune AI?',
    'Diese KI-Verbindung entfernen?','Supprimer cette connexion IA ?',
    '¿Eliminar esta conexión de IA?','Rimuovere questa connessione IA?'],
  aiCatalogPrivacy:[
    'The model receives your description and metadata for all eligible tables (table and column names, types, keys and relationships). No rows are sent.',
    'Modelul primește descrierea ta și metadatele tuturor tabelelor eligibile (nume de tabele și coloane, tipuri, chei și relații). Rândurile rămân la tine.',
    'Das Modell erhält Ihre Beschreibung und die Metadaten aller geeigneten Tabellen (Tabellen- und Spaltennamen, Typen, Schlüssel und Beziehungen). Es werden keine Datenzeilen gesendet.',
    'Le modèle reçoit votre description et les métadonnées de toutes les tables éligibles (noms des tables et colonnes, types, clés et relations). Aucune ligne de données n’est envoyée.',
    'El modelo recibe tu descripción y los metadatos de todas las tablas aptas (nombres de tablas y columnas, tipos, claves y relaciones). No se envían filas.',
    'Il modello riceve la descrizione e i metadati di tutte le tabelle idonee (nomi di tabelle e colonne, tipi, chiavi e relazioni). Le righe restano in locale.'
  ],
  aiPrivacy:[
    'The model receives any description you enter and metadata only for the selected tables (names, types, keys and relationships). No rows are sent.',
    'Modelul primește descrierea, dacă o completezi, și doar metadatele tabelelor alese (nume, tipuri, chei și relații). Rândurile rămân la tine.',
    'Das Modell erhält die optionale Beschreibung und nur die Metadaten der ausgewählten Tabellen (Namen, Typen, Schlüssel und Beziehungen). Es werden keine Datenzeilen gesendet.',
    'Le modèle reçoit la description éventuelle et les métadonnées des seules tables choisies (noms, types, clés et relations). Aucune ligne de données n’est envoyée.',
    'El modelo recibe tu descripción, si la añades, y solo los metadatos de las tablas elegidas (nombres, tipos, claves y relaciones). No se envían filas.',
    'Il modello riceve la descrizione, se presente, e i metadati delle sole tabelle scelte (nomi, tipi, chiavi e relazioni). Le righe restano in locale.'
  ],
  aiRelated:['Related tables','Tabele asociate','Verknüpfte Tabellen','Tables liées','Tablas relacionadas','Tabelle collegate'],
  aiNoRoot:[
    'No table has a unique, non-null key.','Niciun tabel nu are o cheie unică fără valori nule.',
    'Keine Tabelle hat einen eindeutigen Schlüssel ohne Nullwerte.','Aucune table ne possède de clé unique sans valeur nulle.',
    'Ninguna tabla tiene una clave única sin valores nulos.','Nessuna tabella ha una chiave univoca senza valori nulli.'
  ],
  aiSelected:['Selection','Selecție','Auswahl','Sélection','Selección','Selezione'],
  aiInclude:['Add a table','Adaugă un tabel','Tabelle hinzufügen','Ajouter une table','Añadir tabla','Aggiungi tabella'],
  aiGenerate:['Suggest an object','Propune un obiect','Objekt vorschlagen','Proposer un objet','Sugerir un objeto','Suggerisci un oggetto'],
  aiWaiting:['Preparing proposal…','Se pregătește propunerea…','Vorschlag wird erstellt…','Préparation de la proposition…','Preparando propuesta…','Preparazione della proposta…'],
  aiPreview:['OpenAI · Object proposal','OpenAI · Obiect propus','OpenAI · Objektvorschlag','OpenAI · Objet proposé','OpenAI · Objeto propuesto','OpenAI · Oggetto proposto'],
  aiReadOnly:['Read only','Doar citire','Nur Lesen','Lecture seule','Solo lectura','Sola lettura'],
  aiReview:[
    'You can edit this proposal before saving. No access is granted.',
    'Poți modifica propunerea înainte de salvare. Nu se acordă permisiuni.',
    'Sie können den Vorschlag vor dem Speichern bearbeiten. Es werden keine Zugriffsrechte vergeben.',
    'Vous pouvez modifier la proposition avant de l’enregistrer. Aucun accès n’est accordé.',
    'Puedes modificar la propuesta antes de guardarla. No se conceden permisos.',
    'Puoi modificare la proposta prima di salvarla. Non vengono concessi permessi.'
  ],
  aiAccept:['Open in editor','Deschide în editor','Im Editor öffnen','Ouvrir dans l’éditeur','Abrir en el editor','Apri nell’editor'],
  'audit.aiSettings':['AI settings','Configurare AI','KI-Einstellungen','Paramètres IA','Configuración de IA','Impostazioni IA'],
  'audit.aiSuggest':['AI proposal','Propunere AI','KI-Vorschlag','Proposition IA','Propuesta de IA','Proposta IA'],
  aiDuplicate:[
    'This object key is already in use.','Cheia obiectului este deja folosită.','Dieser Objektschlüssel ist bereits vergeben.',
    'Cette clé d’objet est déjà utilisée.','Esta clave de objeto ya está en uso.','Questa chiave oggetto è già in uso.'
  ],
  'aiType.string':['Text','Text','Text','Texte','Texto','Testo'],
  'aiType.boolean':['Yes / No','Da / Nu','Ja / Nein','Oui / Non','Sí / No','Sì / No'],
  'aiType.decimal':['Decimal','Zecimal','Dezimalzahl','Décimal','Decimal','Decimale'],
  'aiType.integer':['Integer','Întreg','Ganzzahl','Entier','Entero','Intero'],
  'aiType.date':['Date','Dată','Datum','Date','Fecha','Data'],
  'aiType.datetime':['Date and time','Dată și oră','Datum und Uhrzeit','Date et heure','Fecha y hora','Data e ora'],
  'ai-config':[
    'Check your AI connection settings.','Verifică setările conexiunii AI.',
    'Prüfen Sie die KI-Verbindung.','Vérifiez les paramètres de connexion IA.',
    'Revisa la configuración de la conexión de IA.','Controlla le impostazioni della connessione IA.'
  ],
  'ai-request':[
    'The model request failed. Please try again.','Cererea către model a eșuat. Încearcă din nou.',
    'Die Modellanfrage ist fehlgeschlagen. Bitte erneut versuchen.','La requête au modèle a échoué. Réessayez.',
    'La solicitud al modelo ha fallado. Vuelve a intentarlo.','La richiesta al modello non è riuscita. Riprova.'
  ],
  'ai-response':[
    'The proposal does not match your schema. Request another proposal.',
    'Propunerea nu corespunde structurii bazei de date. Cere o nouă propunere.',
    'Der Vorschlag passt nicht zu Ihrem Datenbankschema. Fordern Sie einen neuen Vorschlag an.',
    'La proposition ne correspond pas au schéma de votre base. Demandez une nouvelle proposition.',
    'La propuesta no coincide con el esquema de la base de datos. Solicita otra propuesta.',
    'La proposta non corrisponde allo schema del database. Richiedi una nuova proposta.'
  ],
  'ai-no-match':[
    'No tables matched your description. Add more detail or choose tables manually.',
    'Nu am găsit tabele potrivite pentru descrierea ta. Adaugă detalii sau alege manual tabelele.',
    'Keine Tabellen passen zur Beschreibung. Ergänzen Sie Details oder wählen Sie die Tabellen manuell aus.',
    'Aucune table ne correspond à la description. Précisez votre demande ou choisissez les tables manuellement.',
    'Ninguna tabla coincide con tu descripción. Añade detalles o elige las tablas manualmente.',
    'Nessuna tabella corrisponde alla descrizione. Aggiungi dettagli o scegli le tabelle manualmente.'
  ],
  'ai-catalog':[
    'The schema is too large. Choose a smaller set of tables manually.',
    'Schema este prea mare. Alege manual mai puține tabele.',
    'Das Schema ist zu groß. Wählen Sie manuell weniger Tabellen aus.',
    'Le schéma est trop volumineux. Sélectionnez moins de tables manuellement.',
    'El esquema es demasiado grande. Selecciona menos tablas manualmente.',
    'Lo schema è troppo grande. Seleziona meno tabelle manualmente.'
  ],
  'ai-selection':[
    'Check your table selection. The proposed object key may already be in use.',
    'Verifică tabelele selectate. Cheia propusă pentru obiect poate fi deja folosită.',
    'Prüfen Sie die Tabellenauswahl. Der vorgeschlagene Objektschlüssel ist möglicherweise schon vergeben.',
    'Vérifiez les tables choisies. La clé d’objet proposée est peut-être déjà utilisée.',
    'Revisa las tablas seleccionadas. Es posible que la clave de objeto propuesta ya esté en uso.',
    'Verifica le tabelle selezionate. La chiave oggetto proposta potrebbe essere già in uso.'
  ]
}
