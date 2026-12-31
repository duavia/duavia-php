import {languages,useLocale} from './language'

const labels:Record<string,string[]>={
  impact:['Schema impact','Impactul modificării schemei','Schemaauswirkungen','Impact du schéma','Impacto del esquema','Impatto dello schema'],
  inspect:['See impact','Vezi impactul','Auswirkungen anzeigen','Voir l’impact','Ver impacto','Vedi impatto'],
  column:['Column','Coloană','Spalte','Colonne','Columna','Colonna'],
  change:['Proposed change','Modificare propusă','Geplante Änderung','Modification proposée','Cambio propuesto','Modifica proposta'],
  typeChange:['Change type','Schimbă tipul','Typ ändern','Modifier le type','Cambiar tipo','Cambia tipo'],
  dropColumn:['Drop column','Șterge coloana','Spalte löschen','Supprimer la colonne','Eliminar columna','Elimina colonna'],
  dropTable:['Drop table','Șterge tabelul','Tabelle löschen','Supprimer la table','Eliminar tabla','Elimina tabella'],
  renameTable:['Rename table','Redenumește tabelul','Tabelle umbenennen','Renommer la table','Renombrar tabla','Rinomina tabella'],
  renameColumn:['Rename column','Redenumește coloana','Spalte umbenennen','Renommer la colonne','Renombrar columna','Rinomina colonna'],
  changeNull:['Change nullability','Schimbă acceptarea valorilor nule','NULL-Zulässigkeit ändern','Modifier la gestion des valeurs nulles','Cambiar aceptación de nulos','Modifica valori nulli ammessi'],
  allowNull:['Allow NULL','Permite NULL','NULL zulassen','Autoriser NULL','Permitir NULL','Consenti NULL'],
  requireValue:['Require a value','Impune o valoare','Wert verlangen','Exiger une valeur','Exigir valor','Richiedi valore'],
  affected:['Affected','Afectat','Betroffen','Affecté','Afectado','Interessato'],
  compatible:['Compatible','Compatibil','Kompatibel','Compatible','Compatible','Compatibile'],
  review:['Review needed','De verificat','Prüfung nötig','À vérifier','Revisar','Da verificare'],
  fraction:['Fractional seconds','Zecimale pentru secunde','Nachkommastellen der Sekunden','Décimales des secondes','Decimales de segundo','Decimali dei secondi'],
  unsigned:['Unsigned','Fără semn','Ohne Vorzeichen','Non signé','Sin signo','Senza segno'],
  none:['No published object uses this source.','Niciun obiect publicat nu folosește această sursă.','Kein veröffentlichtes Objekt nutzt diese Quelle.','Aucun objet publié n’utilise cette source.','Ningún objeto publicado usa esta fuente.','Nessun oggetto pubblicato usa questa origine.'],
  connections:['Connections','Conexiuni','Verbindungen','Connexions','Conexiones','Connessioni'],
  requiredValue:['Required on creation','Obligatoriu la creare','Bei Erstellung erforderlich','Obligatoire à la création','Obligatorio al crear','Obbligatorio alla creazione']
}

export function useImpactText(){
  const {lang,t}=useLocale()
  const i=Object.keys(languages).indexOf(lang)
  return (key:string)=>labels[key]?.[i]??t(key)
}
