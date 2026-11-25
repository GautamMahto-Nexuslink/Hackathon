---
id: MAN-HP200
title: HP-200 Hydraulic Press - Troubleshooting & Maintenance Manual (Rev 4)
source_type: manual
language: en
assets: HP-200-02, HP-200-05
plant: Chakan
url: dms://manuals/HP-200/troubleshooting-rev4.pdf
---
## 1. Alarm code reference
E-21 Hydraulic oil temperature high (above 60 C at tank sensor TS-1). Press continues in reduced-speed mode; at 70 C the HMI forces a cycle stop.
E-34 System pressure low (below 180 bar during pressing stroke). Check relief valve setting and main cylinder seals.
E-40 Safety light curtain interrupted or faulted. Do not bypass. Only a certified electrician may test the curtain.
E-52 Oil level low in tank (float switch LS-2).

## 4. E-21 Oil temperature high - diagnosis
Normal operating oil temperature is 40-55 C. Most common causes, in order of frequency:
(a) Clogged return-line filter element (part HF-RT-10). A clogged filter raises back-pressure and heat. Check the differential pressure indicator on the filter housing: red band means replace.
(b) Oil cooler fan not running or running slow (fan motor part FAN-OC-24). Listen for abnormal noise; check the 24V supply at terminal X4.
(c) Low oil level (also raises E-52). Top up only with ISO VG 68 oil (part HO-68).
(d) Relief valve set too low, causing continuous bypass and heating.
Before any check on the hydraulic circuit, apply Lockout-Tagout per SOP-SAF-007 and release stored pressure from the accumulator.

## 5. Replacing the return-line filter element
1. Stop the press, apply LOTO (SOP-SAF-007), confirm zero pressure on gauge PG-3.
2. Let oil cool below 45 C before opening the housing.
3. Unscrew the filter bowl, remove the element HF-RT-10. Approved alternate: HF-RT-10A.
4. Fit new element with a new O-ring, lubricate with clean oil, hand-tighten plus a quarter turn.
5. Restart, bleed air, check for leaks, monitor oil temperature for 30 minutes.
Estimated time: 40 minutes. Torque on bowl: 25 Nm.

## 6. E-34 Pressure low / slow ram
If pressure is below 180 bar with correct relief valve setting, the main cylinder seal kit (SK-HP200-CYL) is likely worn. Seal replacement needs a planned shutdown of about 6 hours and two technicians.

## 9. Preventive maintenance intervals
Daily: oil level, oil temperature, leaks, light curtain function test.
Monthly: filter differential indicator, cooler fan bearing grease.
Every 2000 hours: replace return-line filter element. Every 8000 hours: oil change and oil analysis.
