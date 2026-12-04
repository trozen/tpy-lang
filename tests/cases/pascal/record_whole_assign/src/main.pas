{ Pascal assigns a whole record or static array by value: `a := b`
  copies, so a later write to b leaves a unchanged. Covers a record at
  module and procedure level, one copied from an array element, from a
  local named like a procedure, from a `var` parameter, a Graph-unit
  record, a TPy-unit function returning its argument, a record type
  named like an internal type marker (`string_view`), a module-level
  static array and a module-level set copied from a record field; a
  TPy-unit factory returning `Own[...]` is copied like any other value
  (the in-tree frontend keeps one lowering); a program variable
  named `copy` is its own. }
program RecordWholeAssign;
uses Graph, PointSource;
type
  TPoint = record
    x: integer;
    y: integer;
  end;
  TArr = array[1..2] of integer;
  string_view = record
    x: integer;
  end;
  TSet = set of 0..31;
  TSetRec = record
    st: TSet;
  end;
var
  ma, mb: TPoint;
  ga, gb: TArr;
  copy: integer;
  sa: TSet;
  sr: TSetRec;

procedure source;
begin
  writeln('source');
end;

procedure from_var(var p: TPoint);
var
  a: TPoint;
begin
  { from a var parameter }
  a := p;
  p.x := 9;
  writeln('var param: ', a.x);
end;

procedure run;
var
  a, b, source: TPoint;
  pts: array[1..2] of TPoint;
  ga, gb: PointType;
begin
  { procedure level, record from a record variable }
  a.x := 1;
  b.x := 2;
  a := b;
  b.x := 3;
  writeln('proc: ', a.x);
  { record from an array element }
  pts[1].x := 6;
  a := pts[1];
  pts[1].x := 7;
  writeln('element: ', a.x);
  { from a local that shadows the procedure `source` }
  source.x := 2;
  a := source;
  source.x := 99;
  writeln('shadow: ', a.x);
  { a Graph-unit record }
  gb.x := 2;
  ga := gb;
  gb.x := 3;
  writeln('graph: ', ga.x);
  { a TPy-unit function's result, which borrows its argument }
  ga := samepoint(gb);
  gb.x := 4;
  writeln('unit function: ', ga.x);
  { a TPy-unit factory returning Own[...]: copied like any other value }
  ga := makepoint();
  writeln('own factory: ', ga.x);
  from_var(b);
  writeln('var param: ', b.x);
end;

procedure named_marker;
var
  a, b: string_view;
begin
  { a record type named like an internal type marker }
  b.x := 2;
  a := b;
  b.x := 3;
  writeln('string_view: ', a.x);
end;

begin
  { module level, record }
  ma.x := 1;
  mb.x := 2;
  ma := mb;
  mb.x := 3;
  writeln('module: ', ma.x);
  { module level, static array }
  ga[1] := 1;
  gb[1] := 2;
  ga := gb;
  gb[1] := 3;
  writeln('array: ', ga[1]);
  { module level, a whole set from a record field }
  sr.st := [1];
  sa := sr.st;
  sr.st := [3];
  writeln('set field: ', 1 in sa);
  { a variable named copy beside the generated copies }
  copy := 7;
  writeln('copy: ', copy);
  run;
  named_marker;
end.
