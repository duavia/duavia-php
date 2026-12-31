import {languages,useLocale} from './language'

const labels:Record<string,string[]>={
  simulation:['Integration simulator','Simulator de integrare','Integrationssimulator','Simulateur d’intégration','Simulador de integración','Simulatore di integrazione'],
  simulate:['Run simulation','Simulează','Simulieren','Simuler','Simular','Simula'],
  proposal:['Proposed access','Acces propus','Vorgeschlagener Zugriff','Accès proposé','Acceso propuesto','Accesso proposto'],
  permissions:['Permissions','Permisiuni','Berechtigungen','Autorisations','Permisos','Autorizzazioni'],
  current:['Current record','Înregistrarea curentă','Aktueller Datensatz','Enregistrement actuel','Registro actual','Record corrente'],
  request:['Requested fields','Câmpuri solicitate','Angeforderte Felder','Champs demandés','Campos solicitados','Campi richiesti'],
  input:['Sent values','Valori trimise','Gesendete Werte','Valeurs envoyées','Valores enviados','Valori inviati'],
  addField:['Add a field','Adaugă un câmp','Feld hinzufügen','Ajouter un champ','Añadir campo','Aggiungi campo'],
  useId:['Use an existing record','Folosește o înregistrare existentă','Bestehenden Datensatz verwenden','Utiliser un enregistrement existant','Usar un registro existente','Usa un record esistente'],
  object:['Object','Obiect','Objekt','Objet','Objeto','Oggetto'],
  allowed:['Allowed','Permis','Erlaubt','Autorisé','Permitido','Consentito'],
  invalid:['Invalid data','Date invalide','Ungültige Daten','Données non valides','Datos no válidos','Dati non validi'],
  destination:['Delivery route','Rută de livrare','Zustellweg','Canal de livraison','Ruta de entrega','Percorso di consegna'],
  'operation-denied':['Operation not permitted','Operație nepermisă','Vorgang nicht erlaubt','Opération interdite','Operación no permitida','Operazione non consentita'],
  'field-denied':['Field not permitted','Câmp nepermis','Feld nicht erlaubt','Champ interdit','Campo no permitido','Campo non consentito'],
  'fields-denied':['Fields not permitted','Câmpuri nepermise','Felder nicht erlaubt','Champs interdits','Campos no permitidos','Campi non consentiti'],
  'filter-denied':['Record excluded by filter','Înregistrare exclusă de filtru','Datensatz herausgefiltert','Enregistrement exclu par le filtre','Registro excluido por el filtro','Record escluso dal filtro'],
  'expected-mismatch':['The stored value differs','Valoarea stocată diferă','Gespeicherter Wert weicht ab','La valeur enregistrée diffère','El valor guardado difiere','Il valore registrato è diverso'],
  'expected-required':['Expected value missing','Lipsește valoarea așteptată','Erwarteter Wert fehlt','Valeur attendue manquante','Falta el valor esperado','Valore atteso mancante'],
  'expected-denied':['Precondition not permitted','Precondiție nepermisă','Vorbedingung nicht erlaubt','Précondition interdite','Precondición no permitida','Precondizione non consentita'],
  'empty-update':['No changes supplied','Lipsesc modificările','Keine Änderungen angegeben','Aucune modification fournie','Faltan los cambios','Nessuna modifica indicata'],
  'missing-required':['Required values missing','Lipsesc valori obligatorii','Pflichtwerte fehlen','Valeurs obligatoires manquantes','Faltan valores obligatorios','Mancano valori obbligatori'],
  'identity-conflict':['ID already in use','ID deja utilizat','ID bereits vergeben','Identifiant déjà utilisé','ID ya utilizado','ID già utilizzato'],
  'identity-unresolved':['Unmapped reference','Referință nemapată','Referenz nicht zugeordnet','Référence non associée','Referencia sin asignar','Riferimento non associato'],
  'not-found':['Record not found','Înregistrarea nu există','Datensatz nicht gefunden','Enregistrement introuvable','Registro no encontrado','Record non trovato'],
  'invalid-filter':['Invalid filter','Filtru invalid','Ungültiger Filter','Filtre non valide','Filtro no válido','Filtro non valido'],
  'partner-owner':['Owner filter required','Este necesar filtrul de proprietar','Eigentümerfilter erforderlich','Filtre propriétaire requis','Se requiere filtro de propietario','Filtro proprietario richiesto']
}

export function useSimulationText(){
  const {lang,t}=useLocale()
  const i=Object.keys(languages).indexOf(lang)
  return (key:string)=>labels[key]?.[i]??t(key)
}
