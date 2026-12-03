# in container: mkstub.sh REAL.so OUT.c  -> C stub exporting every defined FUNC (returns -1) and OBJECT of REAL.so
readelf --dyn-syms -W "$1" 2>/dev/null | awk '$7!="UND" && $8!="" && ($4=="FUNC"||$4=="OBJECT"){print $4, $3, $8}' | sed 's/@.*//' | sort -u > /tmp/syms
{ echo '/* stub: every call fails with -1 so callers use the CPU path */'
  awk '$1=="FUNC"{printf "int %s() { return -1; }\n", $3}' /tmp/syms
  awk '$1=="OBJECT"{printf "char %s[%d] __attribute__((used));\n", $3, ($2>0?$2:8)}' /tmp/syms
} > "$2"
