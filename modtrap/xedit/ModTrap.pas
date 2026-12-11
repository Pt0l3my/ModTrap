{
  ModTrap's script for xEdit (ModTrap's design, section 6.2). Our own code; MIT licence.

  Mode "report": for each dependant plugin named in the job, list every record and element that needs one of
  the trapped plugins. It changes nothing in any loaded plugin.

  The job is a text file beside this script, modtrap-job.txt, of key=value lines written by ModTrap:
    format=modtrap-job/1   mode=report   out=<report file>   progress=<progress file>
    trap.count=N  trap.0=<plugin> ...     dep.count=N  dep.0=<plugin> ...
    touch.count=N  touch.0=<plugin> ...   the plugins whose own changes are to be told (the trapped plugins and
                                          the patches made for them); may be absent
    made.count=N  made.0=<plugin> ...     the plugins a tool made: they have no say in which version of a
                                          record wins (see ReportTouched); may be absent
  The report is tab-separated lines; the first field says what the line is:
    H  format, mode, xEdit's version
    F  a dependant: file, records, masters (comma separated)
    R  a record that needs a trapped plugin: file, signature, form id, the plugin the record belongs to,
       1 if that plugin is trapped (the dependant overrides a trapped plugin's own record) else 0, editor id
    E  an element of such a record that points at a trapped plugin: file, the record's form id, the element's
       path, the plugin and form id it points at, and the chain of elements from it up to its record (see ChainOf)
    C  for a record that belongs to another plugin, one line for each of its parts (the record's direct
       elements) that needs a trapped plugin, saying where that part comes from (see ReportCarried): file, the
       record's form id, the part's name, what kind of element it is, the plugin loaded before the dependant
       whose version of the part is the same ("" if none), the dependant's last master whose version of the
       part needs no trapped plugin ("" if none), how that version stands ("present", "absent", or "needs"
       and a plugin the dependant does not have as a master), how many entries of the part need a trapped
       plugin, and 1 if the part without those entries is what that master has, else 0
    G  for a list among those parts, one line for each of its entries that needs a trapped plugin (see
       ReportEntry): file, the record's form id, the list's name, the entry's place in it, the plugin loaded
       before the dependant whose version of the list has the very same entry ("" if none), and 1 if taking
       the entry out would join the conditions on either side of it differently, else 0
    K  for such an entry that is a condition (see ReportCondition): file, the record's form id, the list's name,
       the entry's place in it, the number of the condition's "Type", and everything the condition holds, as
       text (its function, the value it compares with, what it is asked about)
    T  a record that a plugin named under touch.N in the job really changes (see ReportTouched): file, the
       record's form id, its signature, the plugin the record belongs to, and the signatures of the fields that
       differ from the version the plugin's author had before them (comma separated; ? where a part that
       differs has no signature of its own)
    W  a record in which such a plugin has a stake (see ReportTouched): as T, with the signatures of the fields
       in which it has the last word and the next in line says something else, or that it changed and no
       plugin that stays says the same
    V  such a plugin has been looked through: file, how many records it changes, in how many it has a stake
    D  a dependant is done: file, records, records needing a trapped plugin
    M  a dependant named in the job is not loaded: file
    U  a loaded plugin xEdit holds as changed although this script changed nothing: file
    P  where xEdit looks for plugins (its data path), and how many files it has loaded
    N  a trapped plugin named in the job is not loaded: file
    X  the end: "ok" or "failed", and a reason
}
unit ModTrap;

var
  slJob, slOut, slProg, slTrap, slNeed, slMasters, slFit, slGone, slMade: TStringList;
  sOut, sProg, gMissing: string;
  gMissed: integer;
  gTainted: integer;

function Clean(s: string): string;
begin
  Result := StringReplace(s, #9, ' ', [rfReplaceAll]);
  Result := StringReplace(Result, #13, ' ', [rfReplaceAll]);
  Result := StringReplace(Result, #10, ' ', [rfReplaceAll]);
end;

// A short wait. The script engine has no Sleep, so this watches the clock.
procedure Pause(ms: integer);
var
  until_, spins: double;
begin
  until_ := Now + ms / 86400000.0;
  spins := 0;
  while Now < until_ do
    spins := spins + 1;
end;

// The progress file is written whole each time. Windows refuses the write while any other program has the file
// open, even for an instant (ModTrap reading it, a virus scanner looking at what was just written). A missed
// write loses nothing: the next line writes the whole list again, and the report says when the script has ended.
procedure Say(s: string);
begin
  slProg.Add(s);
  try
    slProg.SaveToFile(sProg);
  except
    gMissed := gMissed + 1;
  end;
  AddMessage('ModTrap: ' + s);
end;

// The report must be written: it is tried again for some seconds before the failure counts as the script's.
procedure SaveReport;
var
  tries: integer;
  saved: boolean;
begin
  saved := False;
  tries := 0;
  while (not saved) and (tries < 40) do begin
    try
      slOut.SaveToFile(sOut);
      saved := True;
    except
      tries := tries + 1;
      Pause(250);
    end;
  end;
  if not saved then
    slOut.SaveToFile(sOut);
end;


function IsTrapped(plugName: string): boolean;
begin
  Result := slTrap.IndexOf(plugName) >= 0;
end;

// Does this element, with everything under it, need a trapped plugin?
function NeedsTrapped(e: IInterface): boolean;
var
  i: integer;
begin
  Result := False;
  slNeed.Clear;
  ReportRequiredMasters(e, slNeed, False, True);
  for i := 0 to Pred(slNeed.Count) do
    if IsTrapped(slNeed[i]) then begin
      Result := True;
      Exit;
    end;
end;

// What lies between an element and its record, lowest first: for each step its name, what kind of element it is,
// what kind of value it holds, how many elements it holds and its place in the one above it. The parts of a step
// are separated by character 31, the steps by character 30. Whether a step is an entry of a list, and whether
// that list may be shortened, is ModTrap's to judge, not this script's.
function ChainOf(leaf: IInterface): string;
var
  cur, cont: IInterface;
  guard: integer;
begin
  Result := '';
  cur := leaf;
  guard := 0;
  while Assigned(cur) and (guard < 64) do begin
    if ElementType(cur) = etMainRecord then
      Exit;
    cont := GetContainer(cur);
    if Result <> '' then
      Result := Result + #30;
    Result := Result + Clean(Name(cur)) + #31 + ElementTypeAsText(cur) + #31 + DefTypeAsText(cur) + #31 +
      IntToStr(ElementCount(cur)) + #31 + IntToStr(IndexOf(cont, cur));
    cur := cont;
    Inc(guard);
  end;
end;

procedure ReportLeaf(plugName, recForm: string; leaf: IInterface);
var
  target: IInterface;
  linkFile, linkForm: string;
begin
  linkFile := '';
  linkForm := '';
  target := LinksTo(leaf);
  if Assigned(target) then
    if ElementType(target) = etMainRecord then begin
      linkFile := GetFileName(GetFile(MasterOrSelf(target)));
      linkForm := IntToHex(GetLoadOrderFormID(target), 8);
    end;
  slOut.Add('E' + #9 + plugName + #9 + recForm + #9 + Clean(Path(leaf)) + #9 + linkFile + #9 + linkForm + #9 + ChainOf(leaf));
end;

// An element with everything under it as text: names and values. Two elements with the same text hold the same.
function Shape(e: IInterface): string;
var
  i: integer;
  child: IInterface;
  sub, all: string;
begin
  if ElementCount(e) = 0 then begin
    Result := Clean(GetEditValue(e));
    Exit;
  end;
  all := '(';
  for i := 0 to Pred(ElementCount(e)) do begin
    child := ElementByIndex(e, i);
    // Bytes the game does not use (xEdit calls them Unused) hold whatever was in memory when a plugin was
    // saved. They differ from plugin to plugin and mean nothing: they are no part of what an element says.
    if Clean(Name(child)) <> 'Unused' then begin
      sub := Shape(child);
      all := all + Clean(Name(child)) + '=' + sub + ';';
    end;
  end;
  Result := all + ')';
end;

// The same text, leaving out the entries that need a trapped plugin; gTainted counts them.
function ShapeWithout(e: IInterface): string;
var
  i: integer;
  child: IInterface;
  sub, all: string;
begin
  gTainted := 0;
  all := '(';
  for i := 0 to Pred(ElementCount(e)) do begin
    child := ElementByIndex(e, i);
    if NeedsTrapped(child) then
      gTainted := gTainted + 1
    else begin
      sub := Shape(child);
      all := all + Clean(Name(child)) + '=' + sub + ';';
    end;
  end;
  Result := all + ')';
end;

// Does everything this element points at lie in the dependant or in its masters? If not, gMissing names one.
function Fits(e: IInterface; depName: string): boolean;
var
  i: integer;
begin
  Result := True;
  gMissing := '';
  slFit.Clear;
  ReportRequiredMasters(e, slFit, False, True);
  for i := 0 to Pred(slFit.Count) do
    if (slMasters.IndexOf(slFit[i]) < 0) and not SameText(slFit[i], depName) then begin
      Result := False;
      gMissing := slFit[i];
      Exit;
    end;
end;

// Where a part of a record comes from. The dependant overrides a record of another plugin, and this part of it
// (one of the record's direct elements) needs a trapped plugin. Among the versions of the record in the plugins
// loaded before the dependant, this finds the last whose version of the part is the same as the dependant's (the
// dependant then only carries that version on), and the last, in a master of the dependant that is not trapped,
// whose version needs no trapped plugin (what the part is without the trapped plugins). It only reads.
procedure ReportCarried(fn, recForm: string; rec, top: IInterface);
var
  m, v, vt: IInterface;
  i, myOrder, order, sameOrder, prevOrder, tainted: integer;
  mine, rest, vfile, sameFile, prevFile, prevState, prevShape, restSame: string;
begin
  m := MasterOrSelf(rec);
  myOrder := GetLoadOrder(GetFile(rec));
  mine := Shape(top);
  tainted := 0;
  rest := '';
  if (ElementTypeAsText(top) = 'etSubRecordArray') or (ElementTypeAsText(top) = 'etArray') then begin
    rest := ShapeWithout(top);
    tainted := gTainted;
  end;
  sameFile := '';
  prevFile := '';
  prevState := '';
  prevShape := '';
  sameOrder := -1;
  prevOrder := -1;
  for i := -1 to Pred(OverrideCount(m)) do begin
    if i < 0 then
      v := m
    else
      v := OverrideByIndex(m, i);
    order := GetLoadOrder(GetFile(v));
    if order < myOrder then begin
      vfile := GetFileName(GetFile(v));
      vt := ElementByName(v, Name(top));
      if Assigned(vt) then
        if (order > sameOrder) and (Shape(vt) = mine) then begin
          sameOrder := order;
          sameFile := vfile;
        end;
      if (order > prevOrder) and (not IsTrapped(vfile)) and (slMasters.IndexOf(vfile) >= 0) then begin
        if not Assigned(vt) then begin
          prevOrder := order;
          prevFile := vfile;
          prevState := 'absent';
          prevShape := '';
        end else if not NeedsTrapped(vt) then begin
          prevOrder := order;
          prevFile := vfile;
          prevShape := Shape(vt);
          if Fits(vt, fn) then
            prevState := 'present'
          else
            prevState := 'needs ' + gMissing;
        end;
      end;
    end;
  end;
  restSame := '0';
  if (tainted > 0) and (prevFile <> '') then
    if ((prevState = 'absent') and (rest = '()')) or ((prevState <> 'absent') and (rest = prevShape)) then
      restSame := '1';
  slOut.Add('C' + #9 + fn + #9 + recForm + #9 + Clean(Name(top)) + #9 + ElementTypeAsText(top) + #9 + sameFile + #9 +
    prevFile + #9 + prevState + #9 + IntToStr(tainted) + #9 + restSame);
end;

// 1 if this entry of a list of conditions is joined to the next by "or", else 0 (also for anything else).
function JoinedByOr(en: IInterface): integer;
var
  typ: IInterface;
begin
  Result := 0;
  typ := ElementByPath(en, 'CTDA\Type');
  if Assigned(typ) then
    if (GetNativeValue(typ) mod 2) = 1 then
      Result := 1;
end;

// Where one entry of a list comes from. The entry needs a trapped plugin. This finds the last plugin loaded
// before the dependant whose version of the same list holds the very same entry: the dependant then did not
// write the entry itself. Conditions joined by "or" form a group that ends at the first one joined by "and";
// taking out the entry that ends a group would join that group to what follows, so that case is told apart.
procedure ReportEntry(fn, recForm: string; rec, top: IInterface; idx: integer);
var
  m, v, vt, en: IInterface;
  i, k, myOrder, order, srcOrder, breaks: integer;
  mine, srcFile: string;
begin
  en := ElementByIndex(top, idx);
  mine := Shape(en);
  m := MasterOrSelf(rec);
  myOrder := GetLoadOrder(GetFile(rec));
  srcFile := '';
  srcOrder := -1;
  for i := -1 to Pred(OverrideCount(m)) do begin
    if i < 0 then
      v := m
    else
      v := OverrideByIndex(m, i);
    order := GetLoadOrder(GetFile(v));
    if (order < myOrder) and (order > srcOrder) then begin
      vt := ElementByName(v, Name(top));
      if Assigned(vt) then
        for k := 0 to Pred(ElementCount(vt)) do
          if Shape(ElementByIndex(vt, k)) = mine then begin
            srcOrder := order;
            srcFile := GetFileName(GetFile(v));
          end;
    end;
  end;
  breaks := 0;
  if idx > 0 then
    if (JoinedByOr(ElementByIndex(top, idx - 1)) = 1) and (JoinedByOr(en) = 0) then
      breaks := 1;
  slOut.Add('G' + #9 + fn + #9 + recForm + #9 + Clean(Name(top)) + #9 + IntToStr(idx) + #9 + srcFile + #9 + IntToStr(breaks));
end;

// What a condition says. For an entry of a list that is a condition: the number of its "Type" (how it compares,
// and its marks), and everything it holds as text, from which ModTrap reads its function and the value it compares
// with. Without this a condition that tests a thing of a trapped plugin could only be left to the owner. It only
// reads.
procedure ReportCondition(fn, recForm: string; top: IInterface; idx: integer);
var
  en, typ: IInterface;
  n: integer;
begin
  en := ElementByIndex(top, idx);
  typ := ElementByPath(en, 'CTDA\Type');
  if not Assigned(typ) then
    Exit;
  // Never the reason a dry run fails: a condition that cannot be told is left out, and stays with the owner.
  try
    n := GetNativeValue(typ);
    slOut.Add('K' + #9 + fn + #9 + recForm + #9 + Clean(Name(top)) + #9 + IntToStr(idx) + #9 + IntToStr(n) + #9 + Shape(en));
  except
  end;
end;

procedure ReportEntries(fn, recForm: string; rec, top: IInterface);
var
  i: integer;
begin
  if (ElementTypeAsText(top) <> 'etSubRecordArray') and (ElementTypeAsText(top) <> 'etArray') then
    Exit;
  for i := 0 to Pred(ElementCount(top)) do
    if NeedsTrapped(ElementByIndex(top, i)) then begin
      ReportEntry(fn, recForm, rec, top, i);
      ReportCondition(fn, recForm, top, i);
    end;
end;

procedure ReportParts(fn, recForm: string; rec: IInterface);
var
  i: integer;
  top: IInterface;
begin
  for i := 0 to Pred(ElementCount(rec)) do begin
    top := ElementByIndex(rec, i);
    if CanContainFormIDs(top) then
      if NeedsTrapped(top) then begin
        ReportCarried(fn, recForm, rec, top);
        ReportEntries(fn, recForm, rec, top);
      end;
  end;
end;

// Every lowest element under el that needs a trapped plugin.
procedure Walk(plugName, recForm: string; el: IInterface);
var
  i: integer;
  child: IInterface;
begin
  for i := 0 to Pred(ElementCount(el)) do begin
    child := ElementByIndex(el, i);
    if CanContainFormIDs(child) then
      if NeedsTrapped(child) then begin
        if ElementCount(child) > 0 then
          Walk(plugName, recForm, child)
        else
          ReportLeaf(plugName, recForm, child);
      end;
  end;
end;

procedure ReportFile(f: IInterface);
var
  i, n, hits: integer;
  e: IInterface;
  fn, own, recForm, masters, trapped: string;
begin
  fn := GetFileName(f);
  n := RecordCount(f);
  masters := '';
  slMasters.Clear;
  for i := 0 to Pred(MasterCount(f)) do begin
    if i > 0 then
      masters := masters + ',';
    masters := masters + GetFileName(MasterByIndex(f, i));
    slMasters.Add(GetFileName(MasterByIndex(f, i)));
  end;
  slOut.Add('F' + #9 + fn + #9 + IntToStr(n) + #9 + masters);
  Say('reading ' + fn + ' (' + IntToStr(n) + ' records)');
  hits := 0;
  for i := 0 to Pred(n) do begin
    e := RecordByIndex(f, i);
    if NeedsTrapped(e) then begin
      Inc(hits);
      own := GetFileName(GetFile(MasterOrSelf(e)));
      recForm := IntToHex(GetLoadOrderFormID(e), 8);
      if IsTrapped(own) then
        trapped := '1'
      else
        trapped := '0';
      slOut.Add('R' + #9 + fn + #9 + Signature(e) + #9 + recForm + #9 + own + #9 + trapped + #9 + Clean(EditorID(e)));
      if trapped = '0' then begin
        Walk(fn, recForm, e);
        ReportParts(fn, recForm, e);
      end;
    end;
    if (i > 0) and (i mod 5000 = 0) then
      Say(fn + ': ' + IntToStr(i) + ' of ' + IntToStr(n) + ' records, ' + IntToStr(hits) + ' need a trapped plugin');
  end;
  slOut.Add('D' + #9 + fn + #9 + IntToStr(n) + #9 + IntToStr(hits));
  SaveReport;
  Say('done ' + fn + ': ' + IntToStr(hits) + ' of ' + IntToStr(n) + ' records need a trapped plugin');
end;

// The signatures of the fields an element stands for: its own if its name begins with one ("XCLR - Regions"),
// else those of what lies under it.
function SigsOf(el: IInterface): string;
var
  i: integer;
  nm, part, all: string;
begin
  nm := Name(el);
  if (Length(nm) > 6) and (Copy(nm, 5, 3) = ' - ') then begin
    Result := Copy(nm, 1, 4);
    Exit;
  end;
  all := '';
  for i := 0 to Pred(ElementCount(el)) do begin
    part := SigsOf(ElementByIndex(el, i));
    if part <> '' then begin
      if all <> '' then
        all := all + ',';
      all := all + part;
    end;
  end;
  Result := all;
end;

// What a plugin itself changes. For each record it holds but does not own, its version is compared, part by
// part, with the version in the last of the plugin's own masters that holds the record (not a trapped one): what
// the plugin's author had before them. xEdit compares what the parts mean, not how they are written: a name kept
// as text is the name kept in a strings file, and a list is the same list in whatever order it was saved. A
// record with no differing part is held but not changed, and is not reported.
//
// A change is not yet a stake. A plugin often says, in a part, what other plugins say too (a value an editor
// writes the same into every plugin it saves), or says it and is overruled by a later plugin. What a tool's
// output may owe to this plugin is narrower: a part in which this plugin has the last word among the plugins no
// tool made, where the version that would win without the leaving plugins says something else; or a part it
// changed in which no plugin that stays says the same (a tool that merges may have taken it from here). Those
// parts are reported as W. The leaving plugins are those named under touch.N; the plugins tools made are named
// under made.N. It only reads.
procedure ReportTouched(f: IInterface);
var
  i, j, k, n, w, myOrder, order, bestOrder, winOrder, aftOrder: integer;
  e, m, v, prev, aft, el, pe: IInterface;
  fn, own, vfile, sigs, wsigs, part, mine: string;
  differs, stake: boolean;
begin
  fn := GetFileName(f);
  slMasters.Clear;
  for i := 0 to Pred(MasterCount(f)) do
    slMasters.Add(GetFileName(MasterByIndex(f, i)));
  myOrder := GetLoadOrder(f);
  n := 0;
  w := 0;
  for i := 0 to Pred(RecordCount(f)) do begin
    e := RecordByIndex(f, i);
    m := MasterOrSelf(e);
    own := GetFileName(GetFile(m));
    if not SameText(own, fn) then begin
      prev := nil;
      aft := nil;
      bestOrder := -1;
      winOrder := -1;
      aftOrder := -1;
      for j := -1 to Pred(OverrideCount(m)) do begin
        if j < 0 then
          v := m
        else
          v := OverrideByIndex(m, j);
        order := GetLoadOrder(GetFile(v));
        vfile := GetFileName(GetFile(v));
        if (order < myOrder) and (order > bestOrder) then begin
          if (slMasters.IndexOf(vfile) >= 0) and (not IsTrapped(vfile)) then begin
            bestOrder := order;
            prev := v;
          end;
        end;
        // Among the plugins no tool made: whose version wins now, and whose would with the leaving ones gone.
        if slMade.IndexOf(vfile) < 0 then begin
          if order > winOrder then
            winOrder := order;
          if (slGone.IndexOf(vfile) < 0) and (order > aftOrder) then begin
            aftOrder := order;
            aft := v;
          end;
        end;
      end;
      sigs := '';
      wsigs := '';
      for k := 0 to Pred(ElementCount(e)) do begin
        el := ElementByIndex(e, k);
        if Name(el) <> 'Record Header' then begin
          mine := Shape(el);
          differs := False;
          if Assigned(prev) then begin
            pe := ElementByName(prev, Name(el));
            differs := not Assigned(pe);
            if Assigned(pe) then
              differs := Shape(pe) <> mine;
          end;
          // A stake, first way: this plugin has the last word on the record, and what would win without it
          // says something else in this part.
          stake := False;
          if (winOrder = myOrder) and Assigned(aft) then begin
            pe := ElementByName(aft, Name(el));
            stake := not Assigned(pe);
            if Assigned(pe) then
              stake := Shape(pe) <> mine;
          end;
          // Second way: it changed the part, and no plugin that stays says the same in it.
          if differs and (not stake) then begin
            stake := True;
            for j := -1 to Pred(OverrideCount(m)) do
              if stake then begin
                if j < 0 then
                  v := m
                else
                  v := OverrideByIndex(m, j);
                vfile := GetFileName(GetFile(v));
                if (slGone.IndexOf(vfile) < 0) and (slMade.IndexOf(vfile) < 0) then begin
                  pe := ElementByName(v, Name(el));
                  if Assigned(pe) then
                    if Shape(pe) = mine then
                      stake := False;
                end;
              end;
          end;
          if differs or stake then begin
            part := SigsOf(el);
            if part = '' then
              part := '?';
            if differs then begin
              if sigs <> '' then
                sigs := sigs + ',';
              sigs := sigs + part;
            end;
            if stake then begin
              if wsigs <> '' then
                wsigs := wsigs + ',';
              wsigs := wsigs + part;
            end;
          end;
        end;
      end;
      if sigs <> '' then begin
        slOut.Add('T' + #9 + fn + #9 + IntToHex(GetLoadOrderFormID(e), 8) + #9 + Signature(e) + #9 + own + #9 + sigs);
        n := n + 1;
      end;
      if wsigs <> '' then begin
        slOut.Add('W' + #9 + fn + #9 + IntToHex(GetLoadOrderFormID(e), 8) + #9 + Signature(e) + #9 + own + #9 + wsigs);
        w := w + 1;
      end;
    end;
  end;
  slOut.Add('V' + #9 + fn + #9 + IntToStr(n) + #9 + IntToStr(w));
  SaveReport;
  Say('looked through ' + fn + ': it changes ' + IntToStr(n) + ' record(s) of other plugins, and has a stake in ' + IntToStr(w));
end;

function FindFile(wanted: string): IInterface;
var
  i: integer;
begin
  Result := nil;
  for i := 0 to Pred(FileCount) do
    if SameText(GetFileName(FileByIndex(i)), wanted) then begin
      Result := FileByIndex(i);
      Exit;
    end;
end;

procedure RunJob;
var
  i, n: integer;
  f: IInterface;
  depName: string;
begin
  slOut.Add('H' + #9 + 'modtrap-report/7' + #9 + slJob.Values['mode'] + #9 + IntToStr(wbVersionNumber));
  n := StrToInt(slJob.Values['trap.count']);
  for i := 0 to Pred(n) do
    slTrap.Add(slJob.Values['trap.' + IntToStr(i)]);
  Say('xEdit has loaded ' + IntToStr(FileCount) + ' files; ' + IntToStr(slTrap.Count) + ' trapped plugin(s)');
  slOut.Add('P' + #9 + DataPath + #9 + IntToStr(FileCount));
  for i := 0 to Pred(slTrap.Count) do
    if not Assigned(FindFile(slTrap[i])) then begin
      slOut.Add('N' + #9 + slTrap[i]);
      Say('not loaded: ' + slTrap[i]);
    end;
  n := StrToInt(slJob.Values['dep.count']);
  for i := 0 to Pred(n) do begin
    depName := slJob.Values['dep.' + IntToStr(i)];
    f := FindFile(depName);
    if Assigned(f) then
      ReportFile(f)
    else begin
      slOut.Add('M' + #9 + depName);
      Say('not loaded: ' + depName);
    end;
  end;
  if slJob.Values['made.count'] <> '' then begin
    n := StrToInt(slJob.Values['made.count']);
    for i := 0 to Pred(n) do
      slMade.Add(slJob.Values['made.' + IntToStr(i)]);
  end;
  for i := 0 to Pred(slTrap.Count) do
    slGone.Add(slTrap[i]);
  if slJob.Values['touch.count'] <> '' then begin
    n := StrToInt(slJob.Values['touch.count']);
    for i := 0 to Pred(n) do
      if slGone.IndexOf(slJob.Values['touch.' + IntToStr(i)]) < 0 then
        slGone.Add(slJob.Values['touch.' + IntToStr(i)]);
    for i := 0 to Pred(n) do begin
      f := FindFile(slJob.Values['touch.' + IntToStr(i)]);
      if Assigned(f) then
        ReportTouched(f);
    end;
  end;
  // This script changed nothing. A plugin xEdit nonetheless holds as changed would be saved when xEdit closes:
  // say so, and take the mark away so that it is not.
  for i := 0 to Pred(FileCount) do begin
    f := FileByIndex(i);
    if GetElementState(f, esUnsaved) then begin
      slOut.Add('U' + #9 + GetFileName(f));
      Say('xEdit holds ' + GetFileName(f) + ' as changed; the mark is cleared so that it is not saved');
      ClearElementState(f, esUnsaved);
    end;
  end;
end;

function Initialize: integer;
begin
  Result := 0;
  gMissed := 0;
  slJob := TStringList.Create;
  slOut := TStringList.Create;
  slProg := TStringList.Create;
  slTrap := TStringList.Create;
  slNeed := TStringList.Create;
  slMasters := TStringList.Create;
  slFit := TStringList.Create;
  slGone := TStringList.Create;
  slMade := TStringList.Create;
  slJob.LoadFromFile(ScriptsPath + 'modtrap-job.txt');
  sOut := slJob.Values['out'];
  sProg := slJob.Values['progress'];
  if (slJob.Values['format'] <> 'modtrap-job/1') or (slJob.Values['mode'] <> 'report') or (sOut = '') or (sProg = '') then begin
    AddMessage('ModTrap: the job file is not one this script understands; nothing was done.');
    Result := 1;
    Exit;
  end;
  Say('started');
  try
    RunJob;
    slOut.Add('X' + #9 + 'ok' + #9);
    SaveReport;
    Say('finished');
  except
    on E: Exception do begin
      slOut.Add('X' + #9 + 'failed' + #9 + Clean(E.Message));
      SaveReport;
      Say('failed: ' + Clean(E.Message));
      raise;    // on to xEdit, whose own log then names the line; ModTrap shows that log's last lines
    end;
  end;
end;

function Finalize: integer;
begin
  Result := 0;
  slJob.Free;
  slOut.Free;
  slProg.Free;
  slTrap.Free;
  slNeed.Free;
  slMasters.Free;
  slGone.Free;
  slMade.Free;
  slFit.Free;
end;

end.
