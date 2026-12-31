import {languages,useLocale} from './language'

const labels:Record<string,string[]>={
  title:['Data reconciliation','Reconciliere date','Datenabgleich','Rapprochement des données','Conciliación de datos','Riconciliazione dati'],
  create:['New comparison','Comparație nouă','Neuer Vergleich','Nouvelle comparaison','Nueva comparación','Nuovo confronto'],
  compare:['Compare','Compară','Vergleichen','Comparer','Comparar','Confronta'],
  collection:['Collection path','Calea colecției','Sammlungspfad','Chemin de la collection','Ruta de la colección','Percorso della raccolta'],
  loadingPartner:['Reading partner data','Se citesc datele partenerului','Partnerdaten werden gelesen','Lecture des données du partenaire','Leyendo datos del socio','Lettura dei dati del partner'],
  loadingLocal:['Comparing records','Se compară înregistrările','Datensätze werden verglichen','Comparaison des enregistrements','Comparando registros','Confronto dei record'],
  equal:['Matches','Identice','Übereinstimmungen','Identiques','Coincidencias','Corrispondenze'],
  differences:['Differences','Diferențe','Abweichungen','Écarts','Diferencias','Differenze'],
  same:['All records match','Toate înregistrările coincid','Alle Datensätze stimmen überein','Tous les enregistrements correspondent','Todos los registros coinciden','Tutti i record corrispondono'],
  partnerMissing:['Only in Duavia','Doar în Duavia','Nur in Duavia','Uniquement dans Duavia','Solo en Duavia','Solo in Duavia'],
  localMissing:['Only at the partner','Doar la partener','Nur beim Partner','Uniquement chez le partenaire','Solo en el socio','Solo presso il partner'],
  different:['Different fields','Câmpuri diferite','Abweichende Felder','Champs différents','Campos diferentes','Campi diversi'],
  proposal:['Proposed values from Duavia','Valori propuse din Duavia','Vorgeschlagene Werte aus Duavia',
    'Valeurs proposées par Duavia','Valores propuestos desde Duavia','Valori proposti da Duavia'],
  fixPartner:['Check the last delivery and resend the record.','Verifică ultima livrare și retrimite înregistrarea.',
    'Letzte Zustellung prüfen und Datensatz erneut senden.','Vérifiez le dernier envoi et renvoyez cet enregistrement.',
    'Comprueba la última entrega y reenvía el registro.','Verifica l’ultima consegna e invia di nuovo il record.'],
  fixLocal:['Check the external ID and the partner’s access filter.','Verifică ID-ul extern și filtrul de acces al partenerului.',
    'Externe ID und Zugriffsfilter des Partners prüfen.','Vérifiez l’identifiant externe et le filtre d’accès du partenaire.',
    'Comprueba el ID externo y el filtro de acceso del socio.','Verifica l’ID esterno e il filtro di accesso del partner.'],
  fixData:['Check the field mapping and sync these values from the authoritative system.',
    'Verifică maparea și sincronizează aceste valori din sistemul de referință.',
    'Feldzuordnung prüfen und diese Werte aus dem führenden System synchronisieren.',
    'Vérifiez le mappage et synchronisez ces valeurs depuis le système de référence.',
    'Revisa la asignación y sincroniza estos valores desde el sistema de referencia.',
    'Verifica la mappatura e sincronizza questi valori dal sistema di riferimento.'],
  noPair:['A readable object and an HTTPS destination are required.','Este necesar un obiect cu drept de citire și o destinație HTTPS.',
    'Ein lesbares Objekt und ein HTTPS-Ziel sind erforderlich.','Un objet accessible en lecture et une destination HTTPS sont requis.',
    'Se requiere un objeto con permiso de lectura y un destino HTTPS.','Servono un oggetto leggibile e una destinazione HTTPS.'],
  'outbound-credential':['Add an outbound token.','Adaugă un token de ieșire.','Token für ausgehende Anfragen hinzufügen.',
    'Ajoutez un jeton sortant.','Añade un token de salida.','Aggiungi un token in uscita.'],
  'partner-duplicate':['Duplicate partner ID','ID duplicat la partener','Doppelte Partner-ID','Identifiant en double chez le partenaire',
    'ID duplicado en el socio','ID duplicato presso il partner'],
  'reconciliation-changed':['Configuration changed. Compare again.','Configurația s-a schimbat. Reia comparația.',
    'Konfiguration geändert. Erneut vergleichen.','La configuration a changé. Relancez la comparaison.',
    'La configuración cambió. Vuelve a comparar.','Configurazione modificata. Ripeti il confronto.'],
  'partner-response':['Invalid partner response','Răspuns invalid de la partener','Ungültige Partnerantwort',
    'Réponse du partenaire non valide','Respuesta no válida del socio','Risposta del partner non valida']
}

export function useReconciliationLabels(){
  const {lang,t,error}=useLocale()
  const index=Object.keys(languages).indexOf(lang)
  return {lang,label:(key:string)=>labels[key]?.[index]??t(key),
    problem:(issue:string)=>labels[issue]?.[index]??error(new Error(issue))}
}
