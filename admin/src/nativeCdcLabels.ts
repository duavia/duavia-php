import {languages,Lang} from './language'

const labels={
  setup:['Configure capture','Configurează captura','Erfassung einrichten','Configurer la capture','Configurar captura','Configura acquisizione'],
  enabled:['Native capture','Captură nativă','Native Erfassung','Capture native','Captura nativa','Acquisizione nativa'],
  slot:['Dedicated replication slot','Slot de replicare dedicat','Eigener Replikationsslot','Slot de réplication dédié','Slot de replicación dedicado','Slot di replica dedicato'],
  publication:['Publication','Publicație','Publikation','Publication','Publicación','Pubblicazione'],
  required:['Requires a PostgreSQL, SQL Server or Oracle source.','Necesită o sursă PostgreSQL, SQL Server sau Oracle.',
    'Erfordert eine PostgreSQL-, SQL Server- oder Oracle-Quelle.','Une source PostgreSQL, SQL Server ou Oracle est requise.',
    'Se requiere un origen PostgreSQL, SQL Server u Oracle.','È necessaria una sorgente PostgreSQL, SQL Server o Oracle.'],
  retained:['The slot stays active on PostgreSQL and can retain WAL.','Slotul rămâne pe PostgreSQL și poate reține fișiere WAL.',
    'Der Slot bleibt in PostgreSQL und kann WAL zurückhalten.','Le slot reste sur PostgreSQL et peut conserver les WAL.',
    'El slot se conserva en PostgreSQL y puede retener WAL.','Lo slot rimane su PostgreSQL e può trattenere i WAL.'],
  sql:['Enable CDC for the source tables first.','Activează mai întâi CDC pentru tabelele sursă.',
    'CDC zuerst für die Quelltabellen aktivieren.','Activez d’abord CDC sur les tables sources.',
    'Activa primero CDC en las tablas de origen.','Attiva prima CDC sulle tabelle di origine.'],
  flashback:['Requires Flashback access on the source tables.','Necesită acces Flashback la tabelele sursă.',
    'Erfordert Flashback-Zugriff auf die Quelltabellen.','L’accès Flashback aux tables sources est requis.',
    'Requiere acceso Flashback a las tablas de origen.','Richiede accesso Flashback alle tabelle di origine.'],
  position:['Last position','Ultima poziție','Letzte Position','Dernière position','Última posición','Ultima posizione'],
  gap:['Capture history expired. Reconnect to compare current data.','Istoricul a expirat. Reconectează sursa pentru a compara datele curente.',
    'Verlauf abgelaufen. Zum Datenabgleich neu verbinden.','Historique expiré. Reconnectez la source pour comparer les données actuelles.',
    'Historial caducado. Reconecta para comparar los datos actuales.','Cronologia scaduta. Riconnetti per confrontare i dati attuali.']
}

export const cdcLabel=(lang:Lang,key:keyof typeof labels)=>labels[key][Object.keys(languages).indexOf(lang)]
