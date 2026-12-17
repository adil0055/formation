---
name: excel
apps: [excel.exe, excel]
---
- Formation opens a new workbook of your own: fill it, and never open the user's files.
- Fill cells straight away by their address, many per turn, without clicking first:
  type "A1" "Item"
  type "B1" "Cost"
  type "B4" "=SUM(B2:B3)"
- A formula starts with = and is stored as the cell's value; read "B4" next turn shows the result.
- Cells are dataitems named like "B2" with their value; cells you have not used yet may be hidden from the view but still work by address.
- To select a range: type its address into the edit "Name Box" (for example "A1:C10"), then key enter.
- Save only if the user asked: key ctrl+s, then choose a name in the Save dialog.
