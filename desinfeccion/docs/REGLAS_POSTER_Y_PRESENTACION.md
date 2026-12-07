# Reglas de redacción: póster y presentación de BIOCLEANER

Reglas que pidió Jose para el póster científico (`BIOCLEANER_Poster_Cientifico.pptx`); también se
aplicaron a la presentación (`Diapositivas_Proyecto_I.pptx`). Revisarlas antes de cualquier cambio.

## Generales
- Título del póster: **BIOCLEANER** (debajo, en pequeño, la descripción del sistema).
- No usar la palabra **"semiautomático"** (ni en el título ni en el objetivo).
- No usar el término **"IAAS"**: decir **contaminación cruzada**.
- No mencionar **equipos electrónicos** (celulares, oxímetros, termómetros digitales…): no entran a la cámara.
- Decir **"hospitales y laboratorios"**, no "consultorios".
- No poner **"254 nm"**.
- No poner textos **entre paréntesis**.
- **Ventilador:** el objetivo específico 2 es la ventilación forzada, así que el póster y la presentación
  lo muestran como parte del diseño (salida "Ventilador · Extracción de aire"). En el equipo físico aún no
  está instalado; el firmware lo tiene listo con `USAR_VENTILADOR` (poner 1 al conectarlo).
- El equipo **no tiene LCD**; en el póster la **fuente lineal no se muestra** en el diagrama.
- Los **objetivos** (general y específicos) deben ser **los oficiales del proyecto**, copiados textualmente
  (ver abajo), no redactados de nuevo: los que se habían inventado fueron observados.

## Introducción
- Sin números de referencia.
- Sin mencionar el ESP32 ni otros componentes.
- Planteamiento: el instrumental médico no crítico pasa de paciente en paciente y provoca contaminación
  cruzada; parte de él no tolera la autoclave ni los químicos; la luz UV-C lo desinfecta en seco y sin calor.

## Problemática
- Centrada en el **instrumental no crítico que no se puede lavar, sumergir ni esterilizar en autoclave**.
- Sin equipos electrónicos, sin "IAAS", sin paréntesis.

## Resultados
- Deben decir si el proyecto **cumple los objetivos**, uno por cada objetivo específico oficial:
  gabinete seguro, ventilación forzada, control automático, dosis germicida.
- **Sin nombres de componentes.**

## Conclusiones
- **Sin nombres de componentes.**

## Diseño del prototipo (columna central)
- Es el único lugar donde aparecen los componentes.
- Diagrama de bloques: Entradas / Control / Salidas; PC y Celular con la **misma descripción**
  ("Control y monitoreo") y unidos al ESP32 solo con un **conector**, sin etiquetas USB/WiFi.

## Referencias
- Cortas: **autor, año, título y qué respalda del proyecto**.
- Interlineado amplio, sin paréntesis.
- Sin referencias sobre celulares u otros equipos electrónicos.

## Objetivos oficiales (textuales)

Fuente: documentos del proyecto en `Escritorio\Universidad` —
`Cárama de Desinfección .docx`, `Perfil Cárama de Desinfección.docx` y
`Archivos sueltos del escritorio\Camara De Desinfeccion.docx` (los tres coinciden, octubre 2026).
El PowerPoint `Diapositivas Proyecto I.pptx` de esa carpeta (septiembre) tiene objetivos ANTIGUOS: no usarlos.

**Objetivo general**

Diseñar una cámara de desinfección UVC controlada mediante sistemas electrónicos para optimizar la
bioseguridad en el proceso de desinfección de materiales e instrumentos de apoyo en laboratorios, centros
de atención primaria y entornos domésticos.

**Objetivos específicos**

1. Diseñar la estructura física y el gabinete metálico seguro del dispositivo para albergar adecuadamente
   los elementos a tratar.
2. Integrar sistemas de ventilación forzada para garantizar la extracción adecuada de ozono y prevenir la
   acumulación de gases tóxicos en el entorno.
3. Implementar un circuito de control electrónico basado en microcontrolador que regule de forma
   automatizada el tiempo de exposición de las lámparas UVC y gestione los interbloqueos de seguridad.
4. Definir los parámetros operativos del sistema en función de la potencia constante de las lámparas, la
   distancia hacia los elementos y la reflexión interna del gabinete para asegurar la dosis germicida requerida.

Los **Resultados** del póster deben responder a estos cuatro objetivos, uno por uno.
