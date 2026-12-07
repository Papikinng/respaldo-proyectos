# Fuente de alimentación lineal regulada · +12 V y +5 V desde 220 V AC

Diseño en Proteus (ISIS para el esquemático, ARES para el PCB). Estado al 26/11/2026: esquemático validado, huellas y polaridades resueltas, **listo para soldar y probar**.

> Los archivos de Proteus (`.pdsprj`) todavía no están en este respaldo.

## 1. Arquitectura y componentes

**Encendido:** switch on/off en la entrada de 220 V, antes del fusible del primario (apaga todo el equipo).

**Entrada AC:** transformador de 220 V AC a 12 V AC, 50 Hz (secundario de 2 cables, sin tap central) a la bornera **J1** (TBLOCK-M2).

**Rectificación:** puente **BR1** KBU1010 (huella KBU4A). Pines centrales (~) = 12 V AC; (+) = ~15.5 V DC; (−) = GND común.

**Protección:** dos portafusibles de 5×20 mm en placa, antes de los capacitores principales: **FUSI1** (rama 12 V) y **FUSI2** (rama 5 V). Hoy ambos con 2 A; idea de pasar FUSI2 a 1 A.

| Rama | Componentes en orden |
|---|---|
| **12 V** | FUSI1 → C1 2200 µF/25 V (bajado de 4700 µF: diseñada para ~0.25 A) → C3 100 nF → **L7812** (TO-220) → C6 100 nF |
| **5 V** | D1 1N4007 (aislamiento) → FUSI2 → C2 2200 µF/25 V → C4 100 nF → **LM7805** (TO-220) → C5 100 nF |

## 2. PCB (ARES) y fabricación

- Portafusibles: dos pads independientes (RESC1 y RESC2) a **20.0 mm**, perforación ampliada **S-100-60**.
- Pistas de potencia: **1.5 mm (T60) a 2.0 mm (T80)**.
- Perforado: guía previa, broca corta, respaldo de madera y rescate de pads si se desvía la broca.

## 3. Carga y medición

- Diseñada para ~0.25 A en cada rama (12 V y 5 V).
- En el equipo de desinfección actual las salidas **no alimentan ninguna carga**: el ESP32 va por USB desde la PC y el equipo ya no tiene ventilador. Las pruebas con carga se hacen con resistencias (paso 7).
- Multímetro **UNI-T UT39C+** (negra en COM, roja en V Ω µA mA °C).

## 4. Observaciones del diseño (revisar antes de soldar)

1. **Fusible en el primario de 220 V.** FUSI1/FUSI2 no protegen ante un corto en BR1 o C1. Agregar fusible lento (T) en el primario; ~250–500 mA para un transformador pequeño (calcular con sus VA). Aislar todo lo de 220 V con termocontraíble.
2. **Margen del 7812.** Necesita ≥ ~14 V en la entrada. Con 12 V AC hay ~15.5 V; con red −10 % y el rizado de C1 con carga (~1.1 V a 0.25 A) puede quedar en ~13.5–14 V. Medir con carga (paso 7.3). Si falla: transformador de 15 V AC o C1 de 3300–4700 µF.
3. **Fusibles lentos.** Los 2200 µF dan un pico al encender. FUSI1: lento de 500 mA basta para ~0.25 A. FUSI2: 1 A.
4. **Disipación del 7805** (entrada ~14.8 V): ~1 W a 0.1 A; ~5 W a 0.5 A → con más de ~0.2 A necesita disipador. El 7812 disipa < 1 W.

## 5. Orden de soldadura (de lo más bajo a lo más alto)

1. D1 — la **banda** (cátodo) hacia FUSI2/C2.
2. Cerámicos C3, C4, C5, C6.
3. Bornera J1 y portafusibles.
4. Puente BR1 — el **+** con la marca de la placa.
5. Reguladores — de frente: **IN – GND – OUT**; la pestaña es GND (pueden compartir disipador).
6. Electrolíticos C1 y C2 al final — la **franja** (negativo) a GND.

Antes de soldar: D1 y los 4 diodos de BR1 en modo diodo → ~0.5–0.7 V en un sentido, **OL** en el otro.

## 6. Inspección sin energía

Visual con lupa: sin puentes de estaño (sobre todo entre pines de los reguladores) y soldaduras brillantes en forma de cono, no bolitas opacas.

| Continuidad entre | Debe dar |
|---|---|
| (−) del puente ↔ (−) de C1/C2, pin central de reguladores, GND de salidas | **Pita** |
| (+) del puente ↔ GND | No pita; la resistencia sube mientras se cargan los capacitores (normal). Fija cerca de 0 Ω = corto |
| Salida 12 V ↔ GND, Salida 5 V ↔ GND | No pita (algunos kΩ es normal) |
| 12 V ↔ 5 V | No pita |
| Pines ~ del puente entre sí | No pita |

## 7. Pruebas con energía

**Primer encendido sin carga**, de ser posible con **lámpara en serie** (foco incandescente de 40–60 W en serie con el primario).

| Punto | Modo | Esperado |
|---|---|---|
| J1 (secundario) | V~ | 12–14 V AC |
| C1 (+ del puente) ↔ GND | V⎓ | ~15–18 V |
| C2 ↔ GND | V⎓ | ~0.7 V menos que C1 |
| Salida 7812 | V⎓ | 11.5–12.5 V |
| Salida 7805 | V⎓ | 4.8–5.2 V |

Apagar y descargar C1/C2 (resistencia de 100 Ω–1 kΩ) antes de tocar la placa.

**Con carga:**
1. Conectar una carga de prueba: en 12 V, resistencia de 47 Ω / 5 W (≈0.25 A); en 5 V, 22 Ω / 2 W (≈0.23 A). Se calientan: no tocarlas.
2. Las salidas no deben bajar más de ~0.1–0.2 V.
3. **Entrada del 7812 (en C1) con la carga conectada: ≥ 14 V.**
4. Corriente: multímetro **en serie**, rango de mA (o borne de 10 A/20 A si puede pasar el máximo del rango). Después **volver la punta roja a V Ω** (si no, al medir voltaje se hace un corto).
5. A los 10–15 min tocar los reguladores: tibios = bien; si no se aguanta el dedo, disipador.
6. Rizado aproximado: V~ sobre C1 con carga → algunos cientos de mV (referencia, no es una medición exacta).

## 8. Si algo falla

| Síntoma | Causa probable |
|---|---|
| Salta el fusible al encender | Corto en C1/C2 o puente; electrolítico invertido; fusible rápido |
| 0 V después del puente | Puente mal orientado; pista cortada o pad levantado |
| Salida ≈ entrada | Regulador con pines invertidos o dañado |
| 0 V en la rama de 5 V | D1 al revés o FUSI2 abierto |
| 12 V cae con carga | Entrada del 7812 < 14 V (punto 4.2) |
| Regulador muy caliente | Bajar corriente o poner disipador |

## Pendiente

- [ ] Agregar los archivos de Proteus (ISIS/ARES).
- [ ] Definir VA del transformador → fusible del primario.
- [ ] Consumo de la electrónica de 5 V → ¿disipador en el 7805?
- [ ] Soldadura, inspección y pruebas (anotar aquí las mediciones reales).
