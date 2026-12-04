{ A record a unit spelled `uses py.X` declares is assigned by value:
  `a := b` copies, so a later write to b leaves a unchanged. }
program RecordAssignPyUnit;
uses py.graph;
procedure run;
var
  a, b: PointType;
begin
  { the copy the translator adds without knowing pointtype's kind }
  b.x := 2;
  a := b;
  b.x := 3;
  writeln('py unit: ', a.x);
end;

begin
  run;
end.
