# Análisis de calidad de los CVs generados

*10 de diciembre de 2026. Corpus: 324 CVs en PDF (29 sep – 10 dic) y los 100 CVs del historial de la app.*

## En una frase

Casi todos los errores nacen de lo mismo: **el código corrige el CV después de que el modelo lo escribe**, en vez de decidir antes qué debe decir. Cada corrección tardía (filtrar y rellenar, esconder empleos ya usados, corregir frases sueltas) abre un error nuevo. Y el calificador interno no busca ninguno de estos errores, así que todos llegan a tus manos con 10/10.

## Qué encontramos

Revisé cada CV con una lista fija de errores (`backend/scripts/cv_audit/`). Porcentaje de CVs con cada error, por semana:

| Semana | CVs | Viñetas repetidas | Misma métrica en 2 empleos | Resumen raro | Idiomas mezclados | Habilidades de relleno | Habilidades duplicadas |
|---|---|---|---|---|---|---|---|
| 12 oct | 31 | 10% | 0% | 16% | 16% | 0% | 74% |
| 19 oct | 36 | 11% | 0% | 11% | 33% | 3% | 67% |
| 9 nov | 21 | 19% | 38% | 10% | 0% | 24% | 10% |
| 16 nov | 98 | 12% | 44% | 18% | 0% | 57% | 9% |
| 23 nov | 41 | 15% | 54% | 17% | 2% | 71% | 7% |
| 30 nov | 23 | 30% | 13% | 43% | 0% | 83% | 4% |
| 7 dic | 33 | 27% | 0% | 27% | 0% | 94% | 15% |

Además, el 100% de los CVs ocupa 2 páginas y escribe empresa y puesto en la misma línea.

**El calificador interno le puso 10/10, con 0 errores, a los 43 CVs del historial que tienen viñetas repetidas o un resumen raro.**

## De dónde nace cada error

| Error | Quién lo causa | Causa raíz | Evidencia |
|---|---|---|---|
| Empresa vacía en los ATS | Código (plantilla) | «Empresa — Puesto  Fechas» en un solo renglón | `lib/cv-template-html.ts:52`, `lib/cv-docx.ts:97` |
| Viñetas repetidas | Código | Descarta viñetas del modelo que no pasan la verificación, rellena con viñetas del perfil hasta el mínimo, y su chequeo de «ya está» no reconoce el mismo hecho dicho con otras palabras | `backend/app/llm/cv_bullets.py:105`; en 13 de 40 pares, una viñeta es copia literal del perfil |
| «Accumulated / Acumulé / Desarrollé 7 años» | Código (prompt del corrector) | El corrector recibe la regla «empieza con verbo en pasado» y «omite el sujeto» y se la aplica al resumen | `backend/app/llm/prompts.py:239`. **Reproducido:** «7+ years of experience…» → «Accumulated 7+ years…» |
| Resumen en 3.ª persona («Ha modernizado… redujo») | Corrector y modelo | Misma regla «omite el sujeto»; el corrector ve cada frase suelta, sin el resto del CV | 37 casos |
| Resumen que habla de un empleo que no sale | Código | El modelo recibe todos los empleos (Grainchain incluido en una vacante de React Native) y el código esconde algunos después de que el modelo ya los usó | `cv_builder.py:237`; el prompt de RN trae «Grainchain» y «Safra» |
| Habilidades de relleno (SAP, Kotlin, SageMaker…) | Código | Cada una de las 11 filas se llena hasta 10 con todo el perfil, aunque la vacante no lo pida | `backend/app/skill_stack.py:459` (`_sort_row`, `_PER_ROW = 10`) |
| Siempre 2 páginas | Código | Consecuencia de lo anterior más 7–8 empleos con 2–4 viñetas cada uno | — |
| «Reducí» en vez de «Reduje» | Sin confirmar | Puede ser el modelo, el traductor o el corrector | 12 casos |
| Steren como empleo | Datos del perfil | Ya corregido (`showInCv: false`) | — |

**Lo que el código sí resolvió bien** (y debe quedarse en el código): idiomas mezclados (33% → 0%), habilidades duplicadas (~70% → <15%) y la misma métrica en dos empleos (54% → 0%). Las tres son reglas duras sobre hechos, no redacción.

## El balance correcto

El patrón es claro:

- **El código acierta cuando decide hechos antes:** qué empleos, qué fechas, qué cifras, qué idioma.
- **El código falla cuando edita texto después:** rellena, recorta, esconde o corrige frases sueltas.
- **El modelo falla cuando escribe sin contexto o con reglas que no aplican:** el corrector ve frases sueltas con reglas de viñeta.

Por eso la regla de diseño es **decidir antes, no corregir después**:

1. **El código arma el insumo exacto del CV antes de llamar al modelo:** solo los empleos que van a salir, los hechos de cada uno con un id (`uffpay.backoffice`, `lumston.volaris_10s_3s`), las habilidades permitidas y cuántas viñetas lleva cada empleo.
2. **El modelo escribe una vez, con todo a la vista,** y cada viñeta dice qué id de hecho usa.
3. **El código valida por estructura, no adivinando texto:** cada id existe y se usa una sola vez, las cifras coinciden con el hecho y no aparecen empresas ni tecnologías fuera de lo permitido. Nada de rellenar con viñetas del perfil.
4. **Un editor final lee el CV completo como reclutador:** repeticiones, frases forzadas, que el resumen cuadre con la experiencia. El código solo comprueba que el editor no metió hechos nuevos.
5. **Una compuerta bloquea:** el revisor de este análisis corre dentro de la app. Si algo falla, se reintenta solo esa parte; si no se arregla, el CV no sale y te dice por qué.

## Costo

- Cada CV hace 1 llamada grande a gpt-5-mini (~40,000 caracteres de prompt, unos 11,000 tokens: **el perfil completo va en cada llamada**, 33,000 caracteres), más 1–2 del corrector y a veces 1 de traducción.
- Las evaluaciones de vacantes son mucho más numerosas que los CVs: 2,029 evaluaciones contra ~330 CVs. Probablemente se lleven la mayor parte del gasto; conviene medirlo aparte.
- Con el punto 1 de arriba, el prompt baja a lo que el CV va a usar (sin empleos escondidos ni hechos de otros carriles). Con el punto 4, el corrector por frases desaparece.
- Pero el costo grande no es el token: es cada CV con errores que mandas. De ~330 CVs, 107 se marcaron como postulados.

## Decisiones (10 dic 2026)

- **Compuerta:** si un CV trae un error, se regenera una vez solo la parte mala; si sigue mal, el CV no sale y explica por qué.
- **Largo:** dos páginas está bien. No se recortan empleos; solo se quita el relleno.
- **Habilidades:** lo que pide la vacante más lo que usaste en los empleos que salen. Una fila sin coincidencias no se muestra.
- **Orden:** directo al rediseño, sin parches intermedios.

## Plan

| # | Cambio | Qué elimina |
|---|---|---|
| 0 | Línea base: 30 vacantes reales del historial, sus CVs con el código actual y el revisor sobre ellos | — (es la medida contra la que se compara todo) |
| 1 | Insumo exacto: el código decide los empleos visibles, las viñetas por empleo y las habilidades permitidas **antes** de llamar al modelo; cada hecho lleva un id | Resumen con empleos ausentes, relleno de habilidades, prompt inflado |
| 2 | Una sola redacción: el modelo escribe resumen y viñetas con todo a la vista; cada viñeta dice qué id usa | — |
| 3 | Validación por estructura: ids existentes y usados una sola vez, cifras iguales al hecho, sin empresas ni tecnologías fuera de lo permitido; sin rellenar con viñetas del perfil | Viñetas repetidas, datos inventados |
| 4 | Editor de CV completo, con reglas distintas para resumen y viñetas, en lugar del corrector por frases | «Accumulated», 3.ª persona, frases forzadas |
| 5 | Compuerta: el revisor dentro de la app; reintenta la parte mala una vez y si no, bloquea y explica; el puntaje refleja errores reales | Que un CV malo llegue a tus manos |
| 6 | Plantilla: empresa en un renglón y puesto en otro (PDF y Word) | Empresa vacía en los ATS |
| 7 | Rastro por CV: qué escribió el modelo y qué cambió cada paso | Errores sin dueño, como «Reducí» |

**Cómo medimos cada paso:** tomamos 30 vacantes reales del historial, generamos los 30 CVs antes y después de cada cambio, y corremos el revisor. Un cambio entra solo si baja errores y no sube ninguno. Así dejamos de parchar a ciegas.

**Algo que haría falta para medir mejor:** hoy no se guarda qué escribió el modelo ni qué cambió cada paso del código. Por eso «Reducí» quedó sin dueño. Guardar ese rastro con cada CV vuelve inmediata la próxima investigación.

## Línea base v0 (10 dic 2026, código actual)

30 vacantes reales del historial (`backend/.cache/baseline/vacancies.json`), 10 combinaciones de carril e idioma. Salidas en `backend/.cache/baseline/v0/`.

| Error | CVs |
|---|---|
| Relleno de habilidades (81 por CV, 50 de relleno) | 30 (100%) |
| Viñetas repetidas | 11 (37%) |
| Resumen raro (3.ª persona, «Acumulé», «Accumulated») | 10 (33%) |
| «Reducí» | 2 (7%) |
| Misma métrica en dos empleos | 1 (3%) |
| Resumen habla de un empleo que no sale | 1 (3%) |
| **Sin ningún error** | **0** |

Calificación interna: 10/10 en los 30. Costo: ~12,300 tokens de entrada y ~4,100 de salida por CV, en 3 llamadas (tailor, traducción, corrector). Sin el relleno de habilidades, 11 de los 30 habrían salido limpios.

```bash
cd backend
.venv/bin/python scripts/cv_audit/baseline.py --out .cache/baseline/v1
.venv/bin/python scripts/cv_audit/audit_json.py .cache/baseline/v1
```

## v1 · habilidades (10 dic 2026)

Medido con `replay.py` sobre las respuestas guardadas de v0, sin llamar al modelo.

- Solo entra lo que pide la vacante o lo que aparece en los empleos, viñetas y proyectos que salen; una fila sin coincidencias no se muestra.
- AWS muestra los servicios usados o pedidos, no un núcleo fijo.
- La fila de Móvil solo sale si la vacante pide móvil («Mobile First» no cuenta).
- Perfil: sinónimos en vez de duplicados («JavaScript moderno», «Experiencia SQL») y habilidades movidas a su categoría (SQS, TypeORM, Spring Boot… estaban en «frontend»).

| | v0 | v1 |
|---|---|---|
| Habilidades por CV | 81 | 39 |
| De relleno por CV | 45 | 0.4 |
| CVs sin ningún error | 0 | 6 |

## Cómo reproducir

```bash
swift backend/scripts/cv_audit/extract.swift /ruta/cvs.json ~/Downloads/Jairo*.pdf
python3 -I backend/scripts/cv_audit/audit.py /ruta   # lee /ruta/cvs.json, escribe audit.csv
```

`audit.py` espera en `cvs.json` los campos `commit` y `commit_time`; el paso que los agrega está en el historial de esta sesión y conviene integrarlo al script. El detector de viñetas repetidas acertó en 12 de 14 casos revisados a mano.

## Paso 2 — viñetas repetidas (11 dic 2026)

**Causa medida:** de 17 pares repetidos en 30 CVs, todos estaban en empleos donde el código rellenó con hechos del perfil que el modelo ya había contado con otras palabras. En los 143 empleos donde no hubo relleno, no hubo ninguna repetida.

**Cambio:**
- Cada hecho del perfil lleva un id en el prompt (`[uffpay.r0]`). El modelo termina cada viñeta con los ids que usó, y el código los quita del texto (`app/llm/fact_ids.py`).
- Cada empleo trae `bullets_required` (3 si coincide con la vacante, 2 si no), con la misma regla que usa el código; antes el modelo escribía 2 donde el código pedía 3.
- El relleno salta los hechos que el modelo ya citó y los parecidos a una viñeta que ya está (`_near_duplicate`). Las viñetas del modelo que repiten un hecho o una idea se descartan.
- Con ids ya no se fuerza la viñeta de alcance.
- Los ids se quitan de todo texto del modelo (se colaron una vez al resumen).

**Resultado** (30 CVs nuevos con el prompt de ids, `v2`, pasados por el código final en `v2-replay`):

| | v0 | v2 |
|---|---|---|
| Viñetas repetidas | 37 % | **0 %** |
| Viñetas del modelo con ids | — | 420/420 |
| Ids colados al CV | — | 0 |
| Viñetas por empleo | 3.24 | 2.65 (sin relleno repetido) |
| Tokens por CV | 12.3k / 4.1k | 13.1k / 4.6k |

El «idioma mezclado» del replay es un artefacto: el replay no tiene traducción guardada para las viñetas nuevas (`replay_gaps`). En una corrida real, esas viñetas sí pasan por el traductor.

**Sigue:**
- Mandar al modelo solo los empleos visibles. Quita «el resumen habla de Grainchain» (10 %) y «misma métrica en dos empleos» (13 %).
- Un editor de CV completo. Quita los problemas del resumen (47 %).

## Paso 3 — modelo nuevo y solo empleos visibles (13 dic 2026)

**Modelo:** OpenAI retiró `gpt-5-mini` (404 `model_not_found`). Se cambió a `gpt-5.4-mini` (`.env`, `.env.example`, `openai_backend.py`). Mismos parámetros (`reasoning_effort`, `verbosity`), sin errores en 60 CVs.

**Empleos visibles:** `visible_companies()` (`app/llm/cv_facts.py`) decide antes de llamar al modelo qué empleos salen (carril, antigüedad, no empleos). `profile_for_prompt(master, vacancy_text)` solo manda esos empleos y sus métricas, y el armado del CV usa la misma función.

**Revisor:** «REST APIs» ya no cuenta como relleno si la vacante o una viñeta dice «RESTful» o «API REST» (falso positivo).

| | v3 (modelo nuevo) | v4 (+ empleos visibles) |
|---|---|---|
| CVs sin ningún error | 19/30 | 17/30 |
| Resumen en 3.ª persona | 8 | 9 |
| Resumen habla de Grainchain | 1 | **0** |
| «Reducí» | 1 (en Grainchain) | **0** |
| Misma métrica en 2 empleos | 0 | 1 (carril Angular: Grainchain sí sale) |
| Relleno de habilidades | 1 | 3 (CloudWatch, que sí está en UffPay: falso positivo del revisor) |
| Tokens de entrada por CV | 13.1k | 12.5k |

La diferencia 19 → 17 es ruido de una sola corrida; los errores que el cambio buscaba quitar desaparecieron. Lo que queda es el resumen (~30 %): toca el editor de CV completo.

## Paso 4 — editor de CV completo (13 dic 2026)

**Causa medida:** los 9 resúmenes en 3.ª persona de v4 venían del modelo, no del corrector. La regla «Never use first person: a CV omits the subject» se leía en español como «escribe en 3.ª persona» («Ha construido…», «Destaca por…»). El corrector no lo arreglaba porque revisaba frases sueltas, sin saber cuál era el resumen.

**Cambio:**
- Prompt del modelo: el resumen es un solo texto; la primera frase es nominal y las siguientes van en primera persona sin pronombre, como las viñetas. Prohibidos «Ha construido», «Destaca por», «Accumulated», «Acumulé».
- El corrector pasa a ser un editor del CV completo: recibe cada texto con lo que es (`summary`, `bullet 2 · UffPay (Full Stack Developer)`, `project · Sortalia`) y reglas distintas para resumen y viñetas. Sigue la misma validación (cifras y nombres intactos).
- `text_quality`: el resumen en 3.ª persona y la apertura forzada son errores; bajan la calificación interna y mandan el texto a la segunda pasada del editor.
- Si el modelo manda el resumen como lista, se une en un párrafo (antes salía «['…', '…']» en el CV: 5 de 30 en la primera corrida del editor).

| | v4 | v6 (editor) |
|---|---|---|
| CVs sin ningún error | 17/30 | **27/30** |
| Resumen raro | 9 | **0** |
| Misma métrica en 2 empleos | 1 | 0 |
| Relleno de habilidades | 3 | 3 (CloudWatch y AWS, que sí están en UffPay; «cloud deployment») |
| Tokens por CV | 12.5k / 3.1k | 13.0k / 3.4k |

Las 3 restantes son el revisor: CloudWatch está en la infraestructura de UffPay. Queda pendiente que la calificación interna refleje errores reales (sigue en 10.0) y la plantilla para ATS.

## Paso 6 — plantilla para ATS (13 dic 2026)

Empresa y fechas en un renglón; el puesto, en cursiva, en el siguiente (PDF: `lib/cv-template-html.ts`; Word: `lib/cv-docx.ts`, dos párrafos). Verificado: el texto que extrae el PDF impreso por Chrome queda «UffPay Ago 2024 – Actualidad» / «Desarrollador Full Stack (React / Node.js)», y el Word trae empresa y puesto en párrafos distintos.

## Paso 5 — compuerta (13 dic 2026)

**Hallazgo previo:** la cola de la app (lotes de 5) usaba otro prompt: perfil completo, sin empleos visibles ni viñetas por empleo, y la vacante cortada a 2,800 caracteres. Todo lo medido arriba era el camino de una vacante. Ahora `tailor_cv_batch` manda un CV por petición, en paralelo, con el prompt medido.

**Compuerta (`app/cv_gate.py`):** al final de `_build_cv` revisa resumen en 3.ª persona o con arranque forzado, resumen que habla de un empleo que no sale, resumen en lista, errores de redacción, viñetas repetidas, la misma mejora en dos empleos y textos que quedaron enteros en el otro idioma. Un intento de arreglo: las repetidas se quitan en código; el resumen y las viñetas con error vuelven al editor solo con ese problema. Si sigue mal, el CV no entra al historial y la cola marca el error con el motivo. La nota interna baja 2 puntos por problema que quede. «Reducí/Conducí» se corrige en código.

**Falsos positivos corregidos con la medición:**
- «Mismas 5 primeras palabras» quitaba logros distintos («Reduje el tiempo de carga de vuelos de 10 s a 3 s» vs «…del carrusel de 28 s a 2 s»): en v7 quitó viñetas buenas en 18 de 30 CVs. La regla de la compuerta exige ≥4 palabras en común, ≥60 % y las mismas cifras. Sobre v0 encuentra las 15 repetidas reales; sobre v6/v7, ninguna.
- Idioma «mixed» (una viñeta en inglés que nombra «Doña Tota» o «Tec de Monterrey») ya no bloquea; solo un texto entero en el otro idioma.

**Medición incompleta:** la corrida v8 se cortó a los 6 CVs: OpenAI respondió 429 `credit_balance_exhausted`. En esos 6, la compuerta bloqueó el único CV que quedó con viñetas en español dentro de un CV en inglés (el traductor también recibió 429). Falta medir las 30 con crédito.
