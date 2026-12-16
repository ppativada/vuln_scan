<?php

declare(strict_types=1);

/*
 * Project Argus PHP extractor.
 *
 * Parses PHP files with nikic/PHP-Parser and prints one JSON document per file describing
 * its structure: namespaces, imports, classes, functions, calls, includes, global/superglobal
 * uses and attributes. It ONLY parses: the analysed code is never included, evaluated or
 * executed.
 *
 * Protocol
 *   argus-extract.php --info      prints {"extractor_version", "php_version", "parser_version",
 *                                 "internal_functions": [...]} and exits.
 *   argus-extract.php             reads JSON lines {"path": "/abs/file.php", "rel": "a/b.php"}
 *                                 from stdin and writes one JSON line per input to stdout.
 */

use PhpParser\Error;
use PhpParser\ErrorHandler\Collecting;
use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Name;
use PhpParser\Node\Scalar;
use PhpParser\Node\Stmt;
use PhpParser\NodeTraverser;
use PhpParser\NodeVisitor\NameResolver;
use PhpParser\NodeVisitorAbstract;
use PhpParser\ParserFactory;

const EXTRACTOR_VERSION = '1';
const MAX_ARGS = 12;
const MAX_ARRAY_ITEMS = 24;
const MAX_DEPTH = 3;
const MAX_STR = 512;
const SUPERGLOBALS = ['_GET', '_POST', '_REQUEST', '_COOKIE', '_FILES', '_SERVER', '_ENV', '_SESSION', 'GLOBALS'];

require __DIR__ . '/../vendor/autoload.php';

ini_set('display_errors', 'stderr');
error_reporting(E_ALL);

final class Extractor extends NodeVisitorAbstract
{
    /** @var array<string, mixed> */
    public array $out;

    private string $namespace = '';
    /** @var list<array{fqn: ?string, extends: ?string}> */
    private array $classStack = [];
    /** @var list<int> */
    private array $fnStack = [];
    /** @var list<array<string, string>> local variable -> class FQN, one map per function scope */
    private array $varTypes = [[]];
    private int $nextKey = 0;
    /** @var array<int, true> spl_object_id of nodes already recorded */
    private array $handled = [];
    /** @var array<int, int> spl_object_id(fn node) -> key */
    private array $fnKeys = [];

    public function __construct(private readonly string $rel)
    {
        $this->out = [
            'namespaces' => [],
            'uses' => [],
            'classes' => [],
            'functions' => [],
            'calls' => [],
            'includes' => [],
            'globals' => [],
        ];
    }

    // ------------------------------------------------------------------ helpers

    private function currentFn(): ?int
    {
        return $this->fnStack === [] ? null : $this->fnStack[count($this->fnStack) - 1];
    }

    private function currentClass(): ?array
    {
        return $this->classStack === [] ? null : $this->classStack[count($this->classStack) - 1];
    }

    private static function str(string $s): string
    {
        return strlen($s) > MAX_STR ? substr($s, 0, MAX_STR) . '…' : $s;
    }

    private static function typeToString(?Node $t): ?string
    {
        if ($t === null) {
            return null;
        }
        if ($t instanceof Node\NullableType) {
            return '?' . self::typeToString($t->type);
        }
        if ($t instanceof Node\UnionType) {
            return implode('|', array_map(fn($x) => self::typeToString($x), $t->types));
        }
        if ($t instanceof Node\IntersectionType) {
            return implode('&', array_map(fn($x) => self::typeToString($x), $t->types));
        }
        if ($t instanceof Node\Identifier) {
            return $t->toString();
        }
        if ($t instanceof Name) {
            return $t->toString();
        }
        return null;
    }

    /** Single class FQN from a type, when it names exactly one class. */
    private static function classFromType(?Node $t): ?string
    {
        if ($t instanceof Node\NullableType) {
            $t = $t->type;
        }
        if ($t instanceof Name) {
            $s = $t->toString();
            $l = strtolower($s);
            if (in_array($l, ['self', 'static', 'parent'], true)) {
                return null;
            }
            return $s;
        }
        return null;
    }

    /** Resolve a class reference (Name or expression) to [ref kind, FQN or null]. */
    private function resolveClassRef(Node $class): array
    {
        if ($class instanceof Name) {
            $l = strtolower($class->toString());
            $cur = $this->currentClass();
            if ($l === 'self' || $l === 'static') {
                return [$l, $cur['fqn'] ?? null];
            }
            if ($l === 'parent') {
                return ['parent', $cur['extends'] ?? null];
            }
            return ['name', $class->toString()];
        }
        if ($class instanceof Expr\Variable && $class->name === 'this') {
            return ['this', $this->currentClass()['fqn'] ?? null];
        }
        if ($class instanceof Expr\Variable && is_string($class->name)) {
            $t = $this->varTypes[count($this->varTypes) - 1][$class->name] ?? null;
            return ['variable', $t];
        }
        return ['dynamic', null];
    }

    /** Static text for a "template" expression (used for include paths and hook names). */
    private function template(Node $e, int $depth = 0): ?string
    {
        if ($depth > 6) {
            return null;
        }
        if ($e instanceof Scalar\String_) {
            return $e->value;
        }
        if ($e instanceof Scalar\MagicConst\Dir) {
            return '{DIR}';
        }
        if ($e instanceof Scalar\MagicConst\File) {
            return '{FILE}';
        }
        if ($e instanceof Expr\BinaryOp\Concat) {
            $l = $this->template($e->left, $depth + 1);
            $r = $this->template($e->right, $depth + 1);
            return ($l === null || $r === null) ? null : $l . $r;
        }
        if ($e instanceof Scalar\InterpolatedString) {
            $s = '';
            foreach ($e->parts as $p) {
                $s .= $p instanceof Node\InterpolatedStringPart ? $p->value : '{VAR}';
            }
            return $s;
        }
        if ($e instanceof Expr\FuncCall && $e->name instanceof Name) {
            $fn = strtolower(ltrim($e->name->toString(), '\\'));
            $arg0 = $e->args[0] ?? null;
            if ($arg0 instanceof Node\Arg && $arg0->value instanceof Scalar\MagicConst\File) {
                if ($fn === 'dirname') {
                    return '{DIR}';
                }
                if ($fn === 'plugin_dir_path' || $fn === 'trailingslashit') {
                    return '{DIR}/';
                }
            }
            if ($fn === 'dirname' && $arg0 instanceof Node\Arg && count($e->args) === 1) {
                $inner = $this->template($arg0->value, $depth + 1);
                return $inner === null ? null : '{DIRNAME:' . $inner . '}';
            }
            return null;
        }
        if ($e instanceof Expr\ConstFetch) {
            return '{CONST:' . $e->name->toString() . '}';
        }
        if ($e instanceof Expr\Variable) {
            return '{VAR}';
        }
        return null;
    }

    /** Compact, depth-limited summary of an argument/value expression. */
    private function summary(?Node $e, int $depth = 0): array
    {
        if ($e === null) {
            return ['t' => 'none'];
        }
        if ($e instanceof Scalar\String_) {
            return ['t' => 'str', 'v' => self::str($e->value)];
        }
        if ($e instanceof Scalar\Int_ || $e instanceof Scalar\Float_) {
            return ['t' => 'num', 'v' => $e->value];
        }
        if ($e instanceof Expr\ConstFetch) {
            $n = strtolower($e->name->toString());
            if ($n === 'true' || $n === 'false') {
                return ['t' => 'bool', 'v' => $n === 'true'];
            }
            if ($n === 'null') {
                return ['t' => 'null'];
            }
            return ['t' => 'const', 'name' => $e->name->toString()];
        }
        if ($e instanceof Expr\ClassConstFetch) {
            [$ref, $cls] = $this->resolveClassRef($e->class);
            $name = $e->name instanceof Node\Identifier ? $e->name->toString() : null;
            if ($name !== null && strtolower($name) === 'class' && $cls !== null) {
                return ['t' => 'str', 'v' => $cls, 'from' => 'class_const'];
            }
            return ['t' => 'class_const', 'class' => $cls, 'ref' => $ref, 'name' => $name];
        }
        if ($e instanceof Scalar\MagicConst\Class_) {
            $cls = $this->currentClass()['fqn'] ?? null;
            return $cls !== null ? ['t' => 'str', 'v' => $cls, 'from' => '__CLASS__'] : ['t' => 'magic', 'name' => '__CLASS__'];
        }
        if ($e instanceof Scalar\MagicConst) {
            return ['t' => 'magic', 'name' => $e->getName()];
        }
        if ($e instanceof Expr\Array_) {
            if ($depth >= MAX_DEPTH) {
                return ['t' => 'array', 'truncated' => true];
            }
            $items = [];
            foreach (array_slice($e->items, 0, MAX_ARRAY_ITEMS) as $item) {
                if ($item === null) {
                    continue;
                }
                $items[] = [
                    'k' => $item->key === null ? null : $this->summary($item->key, $depth + 1),
                    'v' => $this->summary($item->value, $depth + 1),
                ];
            }
            $r = ['t' => 'array', 'items' => $items];
            if (count($e->items) > MAX_ARRAY_ITEMS) {
                $r['truncated'] = true;
            }
            return $r;
        }
        if ($e instanceof Expr\Closure || $e instanceof Expr\ArrowFunction) {
            return ['t' => 'closure', 'line' => $e->getStartLine(), 'end' => $e->getEndLine()];
        }
        if ($e instanceof Expr\Variable) {
            if (is_string($e->name)) {
                if (in_array($e->name, SUPERGLOBALS, true)) {
                    return ['t' => 'superglobal', 'name' => '$' . $e->name];
                }
                $r = ['t' => 'var', 'name' => $e->name];
                $type = $e->name === 'this'
                    ? ($this->currentClass()['fqn'] ?? null)
                    : ($this->varTypes[count($this->varTypes) - 1][$e->name] ?? null);
                if ($type !== null) {
                    $r['class'] = $type;
                }
                return $r;
            }
            return ['t' => 'expr', 'kind' => 'Expr_Variable'];
        }
        if ($e instanceof Expr\ArrayDimFetch && $e->var instanceof Expr\Variable && is_string($e->var->name)
            && in_array($e->var->name, SUPERGLOBALS, true)) {
            $key = $e->dim instanceof Scalar\String_ ? $e->dim->value : null;
            return ['t' => 'superglobal', 'name' => '$' . $e->var->name, 'key' => $key];
        }
        if ($e instanceof Expr\PropertyFetch && $e->var instanceof Expr\Variable && $e->name instanceof Node\Identifier) {
            return ['t' => 'prop', 'obj' => is_string($e->var->name) ? $e->var->name : null, 'name' => $e->name->toString()];
        }
        if ($e instanceof Expr\FuncCall && $e->name instanceof Name) {
            return ['t' => 'call', 'name' => $e->name->toString()];
        }
        if ($e instanceof Expr\BinaryOp\Concat || $e instanceof Scalar\InterpolatedString) {
            $tpl = $this->template($e);
            return $tpl !== null ? ['t' => 'template', 'v' => self::str($tpl)] : ['t' => 'expr', 'kind' => $e->getType()];
        }
        return ['t' => 'expr', 'kind' => $e->getType()];
    }

    /** @param array<Node\Arg|Node\VariadicPlaceholder> $args */
    private function args(array $args): array
    {
        $out = [];
        foreach (array_slice($args, 0, MAX_ARGS) as $a) {
            if ($a instanceof Node\VariadicPlaceholder) {
                $out[] = ['t' => 'first_class_callable'];
                continue;
            }
            $s = $this->summary($a->value);
            if ($a->name !== null) {
                $s['named'] = $a->name->toString();
            }
            if ($a->unpack) {
                $s['spread'] = true;
            }
            $out[] = $s;
        }
        return $out;
    }

    private function attributes(array $groups): array
    {
        $out = [];
        foreach ($groups as $g) {
            foreach ($g->attrs as $attr) {
                $out[] = ['name' => $attr->name->toString(), 'args' => $this->args($attr->args), 'line' => $attr->getStartLine()];
            }
        }
        return $out;
    }

    private static function annotations(?\PhpParser\Comment\Doc $doc): array
    {
        if ($doc === null) {
            return [];
        }
        $out = [];
        if (preg_match_all('/^[\s\*]*@([A-Za-z_\\\\][\w\\\\]*)\s*(\(.*)?$/m', $doc->getText(), $m, PREG_SET_ORDER)) {
            foreach (array_slice($m, 0, 20) as $x) {
                $out[] = ['name' => $x[1], 'text' => self::str(trim($x[2] ?? ''))];
            }
        }
        return $out;
    }

    private function beginFunction(Node $node, string $kind, ?string $name, ?string $fqn): void
    {
        $key = $this->nextKey++;
        $this->fnKeys[spl_object_id($node)] = $key;
        $cls = $this->currentClass();
        $params = [];
        $types = [];
        foreach ($node->getParams() as $p) {
            $pname = $p->var instanceof Expr\Variable && is_string($p->var->name) ? $p->var->name : null;
            $ptype = self::typeToString($p->type);
            $params[] = [
                'name' => $pname,
                'type' => $ptype,
                'default' => $p->default === null ? null : $this->summary($p->default),
                'byref' => $p->byRef,
                'variadic' => $p->variadic,
                'promoted' => $p->flags !== 0,
            ];
            $pc = self::classFromType($p->type);
            if ($pname !== null && $pc !== null) {
                $types[$pname] = $pc;
            }
        }
        $fn = [
            'key' => $key,
            'kind' => $kind,
            'name' => $name,
            'fqn' => $fqn,
            'class_fqn' => in_array($kind, ['method'], true) ? ($cls['fqn'] ?? null) : null,
            'parent_key' => $this->currentFn(),
            'params' => $params,
            'return_type' => self::typeToString($node->getReturnType()),
            'by_ref' => $node->returnsByRef(),
            'start' => $node->getStartLine(),
            'end' => $node->getEndLine(),
            'attributes' => $this->attributes($node->getAttrGroups()),
            'annotations' => self::annotations($node->getDocComment()),
            'metrics' => ['branches' => 0, 'loops' => 0, 'try' => 0, 'catch' => 0, 'returns' => 0, 'throws' => 0, 'echo' => 0, 'yields' => 0],
        ];
        if ($node instanceof Stmt\ClassMethod) {
            $fn['visibility'] = $node->isPrivate() ? 'private' : ($node->isProtected() ? 'protected' : 'public');
            $fn['static'] = $node->isStatic();
            $fn['abstract'] = $node->isAbstract();
            $fn['final'] = $node->isFinal();
        } else {
            $fn['visibility'] = null;
            $fn['static'] = $node instanceof Expr\Closure || $node instanceof Expr\ArrowFunction ? $node->static : false;
            $fn['abstract'] = false;
            $fn['final'] = false;
        }
        if ($node instanceof Expr\Closure) {
            $fn['closure_uses'] = array_map(fn($u) => ['name' => is_string($u->var->name) ? $u->var->name : null, 'byref' => $u->byRef], $node->uses);
        }
        $this->out['functions'][] = $fn;
        $this->fnStack[] = $key;
        // Closures/arrow functions inherit the parent's inferred variable types (arrow fns
        // capture by value; closures only see `use`d vars, but $this and parameters matter most).
        $inherit = ($kind === 'closure' || $kind === 'arrow_function') ? end($this->varTypes) : [];
        $this->varTypes[] = array_merge($inherit ?: [], $types);
    }

    private function metric(string $name, int $n = 1): void
    {
        $k = $this->currentFn();
        if ($k === null) {
            return;
        }
        // keys are dense indexes into out['functions']
        $this->out['functions'][$k]['metrics'][$name] += $n;
    }

    private function call(string $kind, Node $node, array $extra): void
    {
        $this->out['calls'][] = array_merge([
            'fn' => $this->currentFn(),
            'kind' => $kind,
            'line' => $node->getStartLine(),
            'args' => $node instanceof Expr\CallLike && !$node->isFirstClassCallable()
                ? $this->args($node->getArgs())
                : ($node instanceof Expr\CallLike ? [['t' => 'first_class_callable']] : []),
        ], $extra);
    }

    // ------------------------------------------------------------------ visitor

    public function enterNode(Node $node)
    {
        if ($node instanceof Stmt\Namespace_) {
            $this->namespace = $node->name?->toString() ?? '';
            $this->out['namespaces'][] = ['name' => $this->namespace, 'line' => $node->getStartLine()];
            return null;
        }
        if ($node instanceof Stmt\Use_ || $node instanceof Stmt\GroupUse) {
            $prefix = $node instanceof Stmt\GroupUse ? $node->prefix->toString() . '\\' : '';
            foreach ($node->uses as $u) {
                $type = $u->type !== Stmt\Use_::TYPE_UNKNOWN ? $u->type : $node->type;
                $this->out['uses'][] = [
                    'kind' => match ($type) { Stmt\Use_::TYPE_FUNCTION => 'function', Stmt\Use_::TYPE_CONSTANT => 'const', default => 'class' },
                    'name' => $prefix . $u->name->toString(),
                    'alias' => $u->getAlias()->toString(),
                    'line' => $u->getStartLine(),
                ];
            }
            return null;
        }
        if ($node instanceof Stmt\ClassLike) {
            $kind = match (true) {
                $node instanceof Stmt\Interface_ => 'interface',
                $node instanceof Stmt\Trait_ => 'trait',
                $node instanceof Stmt\Enum_ => 'enum',
                default => 'class',
            };
            $fqn = isset($node->namespacedName) ? $node->namespacedName->toString() : null;
            $anonymous = $fqn === null;
            if ($anonymous) {
                $fqn = 'class@anonymous:' . $this->rel . ':' . $node->getStartLine();
            }
            $extends = [];
            if ($node instanceof Stmt\Class_ && $node->extends !== null) {
                $extends = [$node->extends->toString()];
            } elseif ($node instanceof Stmt\Interface_) {
                $extends = array_map(fn($n) => $n->toString(), $node->extends);
            }
            $implements = ($node instanceof Stmt\Class_ || $node instanceof Stmt\Enum_)
                ? array_map(fn($n) => $n->toString(), $node->implements) : [];
            $traits = [];
            foreach ($node->getTraitUses() as $tu) {
                foreach ($tu->traits as $t) {
                    $traits[] = $t->toString();
                }
            }
            $this->out['classes'][] = [
                'kind' => $kind,
                'name' => $anonymous ? null : $node->name->toString(),
                'fqn' => $fqn,
                'anonymous' => $anonymous,
                'namespace' => $this->namespace,
                'extends' => $extends,
                'implements' => $implements,
                'traits' => $traits,
                'abstract' => $node instanceof Stmt\Class_ && $node->isAbstract(),
                'final' => $node instanceof Stmt\Class_ && $node->isFinal(),
                'start' => $node->getStartLine(),
                'end' => $node->getEndLine(),
                'attributes' => $this->attributes($node->attrGroups),
                'annotations' => self::annotations($node->getDocComment()),
                'properties' => $this->properties($node),
            ];
            $this->classStack[] = ['fqn' => $fqn, 'extends' => $extends[0] ?? null];
            return null;
        }
        if ($node instanceof Stmt\Function_) {
            $this->beginFunction($node, 'function', $node->name->toString(), $node->namespacedName?->toString() ?? $node->name->toString());
            return null;
        }
        if ($node instanceof Stmt\ClassMethod) {
            $cls = $this->currentClass()['fqn'] ?? '?';
            $this->beginFunction($node, 'method', $node->name->toString(), $cls . '::' . $node->name->toString());
            return null;
        }
        if ($node instanceof Expr\Closure) {
            $this->beginFunction($node, 'closure', null, null);
            return null;
        }
        if ($node instanceof Expr\ArrowFunction) {
            $this->beginFunction($node, 'arrow_function', null, null);
            return null;
        }

        // ---- metrics
        if ($node instanceof Stmt\If_ || $node instanceof Stmt\ElseIf_ || $node instanceof Stmt\Case_
            || $node instanceof Expr\Ternary || $node instanceof Node\MatchArm) {
            $this->metric('branches');
        } elseif ($node instanceof Stmt\For_ || $node instanceof Stmt\Foreach_ || $node instanceof Stmt\While_ || $node instanceof Stmt\Do_) {
            $this->metric('loops');
        } elseif ($node instanceof Stmt\TryCatch) {
            $this->metric('try');
        } elseif ($node instanceof Stmt\Catch_) {
            $this->metric('catch');
        } elseif ($node instanceof Stmt\Return_) {
            $this->metric('returns');
        } elseif ($node instanceof Expr\Throw_) {
            $this->metric('throws');
        } elseif ($node instanceof Stmt\Echo_ || $node instanceof Expr\Print_) {
            $this->metric('echo');
        } elseif ($node instanceof Expr\Yield_ || $node instanceof Expr\YieldFrom) {
            $this->metric('yields');
        }

        // ---- local type inference: $x = new Foo(...)
        if ($node instanceof Expr\Assign && $node->var instanceof Expr\Variable && is_string($node->var->name)
            && $node->expr instanceof Expr\New_ && $node->expr->class instanceof Name) {
            [$ref, $cls] = $this->resolveClassRef($node->expr->class);
            if ($cls !== null) {
                $this->varTypes[count($this->varTypes) - 1][$node->var->name] = $cls;
            }
        }

        // ---- calls
        if ($node instanceof Expr\FuncCall) {
            if ($node->name instanceof Name) {
                $ns = $node->name->getAttribute('namespacedName');
                $this->call('function', $node, [
                    'name' => $ns !== null ? $ns->toString() : $node->name->toString(),
                    'fallback' => $ns !== null ? $node->name->toString() : null,
                    'dynamic' => false,
                ]);
            } else {
                $this->call('function', $node, ['name' => null, 'dynamic' => true, 'callee' => $this->summary($node->name)]);
            }
            return null;
        }
        if ($node instanceof Expr\MethodCall || $node instanceof Expr\NullsafeMethodCall) {
            $method = $node->name instanceof Node\Identifier ? $node->name->toString() : null;
            [$ref, $cls] = $this->resolveClassRef($node->var);
            $recv = $node->var instanceof Expr\Variable && is_string($node->var->name) ? '$' . $node->var->name : $node->var->getType();
            $this->call('method', $node, [
                'name' => $method,
                'dynamic' => $method === null,
                'receiver' => $recv,
                'class_ref' => $ref,
                'class' => $cls,
                'nullsafe' => $node instanceof Expr\NullsafeMethodCall,
            ]);
            return null;
        }
        if ($node instanceof Expr\StaticCall) {
            $method = $node->name instanceof Node\Identifier ? $node->name->toString() : null;
            [$ref, $cls] = $this->resolveClassRef($node->class);
            $this->call('static', $node, [
                'name' => $method,
                'dynamic' => $method === null || $ref === 'dynamic',
                'class_ref' => $ref,
                'class' => $cls,
            ]);
            return null;
        }
        if ($node instanceof Expr\New_) {
            if ($node->class instanceof Stmt\Class_) {
                $cls = 'class@anonymous:' . $this->rel . ':' . $node->class->getStartLine();
                $this->call('new', $node, ['name' => '__construct', 'class_ref' => 'anonymous', 'class' => $cls, 'dynamic' => false]);
            } else {
                [$ref, $cls] = $this->resolveClassRef($node->class);
                $this->call('new', $node, ['name' => '__construct', 'class_ref' => $ref, 'class' => $cls, 'dynamic' => $ref === 'dynamic' || $ref === 'variable']);
            }
            return null;
        }

        // ---- includes
        if ($node instanceof Expr\Include_) {
            $kind = match ($node->type) {
                Expr\Include_::TYPE_INCLUDE => 'include',
                Expr\Include_::TYPE_INCLUDE_ONCE => 'include_once',
                Expr\Include_::TYPE_REQUIRE => 'require',
                default => 'require_once',
            };
            $this->out['includes'][] = [
                'fn' => $this->currentFn(),
                'kind' => $kind,
                'template' => $this->template($node->expr),
                'expr' => $this->summary($node->expr),
                'line' => $node->getStartLine(),
            ];
            return null;
        }

        // ---- globals and superglobals
        if ($node instanceof Stmt\Global_) {
            foreach ($node->vars as $v) {
                if ($v instanceof Expr\Variable && is_string($v->name)) {
                    $this->out['globals'][] = ['fn' => $this->currentFn(), 'kind' => 'global', 'name' => '$' . $v->name, 'key' => null, 'line' => $node->getStartLine()];
                }
            }
            return null;
        }
        if ($node instanceof Expr\ArrayDimFetch && $node->var instanceof Expr\Variable && is_string($node->var->name)
            && in_array($node->var->name, SUPERGLOBALS, true)) {
            $this->handled[spl_object_id($node->var)] = true;
            $this->out['globals'][] = [
                'fn' => $this->currentFn(),
                'kind' => 'superglobal',
                'name' => '$' . $node->var->name,
                'key' => $node->dim instanceof Scalar\String_ ? self::str($node->dim->value) : null,
                'line' => $node->getStartLine(),
            ];
            return null;
        }
        if ($node instanceof Expr\Variable && is_string($node->name) && in_array($node->name, SUPERGLOBALS, true)
            && !isset($this->handled[spl_object_id($node)])) {
            $this->out['globals'][] = ['fn' => $this->currentFn(), 'kind' => 'superglobal', 'name' => '$' . $node->name, 'key' => null, 'line' => $node->getStartLine()];
        }
        return null;
    }

    private function properties(Stmt\ClassLike $node): array
    {
        $out = [];
        foreach ($node->getProperties() as $p) {
            foreach ($p->props as $pp) {
                $out[] = [
                    'name' => $pp->name->toString(),
                    'type' => self::typeToString($p->type),
                    'visibility' => $p->isPrivate() ? 'private' : ($p->isProtected() ? 'protected' : 'public'),
                    'static' => $p->isStatic(),
                ];
            }
        }
        return array_slice($out, 0, 100);
    }

    public function leaveNode(Node $node)
    {
        if ($node instanceof Stmt\ClassLike) {
            array_pop($this->classStack);
        } elseif ($node instanceof Stmt\Function_ || $node instanceof Stmt\ClassMethod
            || $node instanceof Expr\Closure || $node instanceof Expr\ArrowFunction) {
            array_pop($this->fnStack);
            array_pop($this->varTypes);
        } elseif ($node instanceof Stmt\Namespace_) {
            $this->namespace = '';
        }
        return null;
    }
}

function extract_file(string $path, string $rel): array
{
    $code = @file_get_contents($path);
    if ($code === false) {
        return ['rel' => $rel, 'status' => 'error', 'errors' => [['message' => 'unreadable file', 'line' => null]]];
    }
    $errors = new Collecting();
    $parser = (new ParserFactory())->createForNewestSupportedVersion();
    try {
        $ast = $parser->parse($code, $errors);
    } catch (Error $e) {
        return ['rel' => $rel, 'status' => 'error', 'errors' => [['message' => $e->getRawMessage(), 'line' => $e->getStartLine()]]];
    }
    $errs = array_map(fn(Error $e) => ['message' => $e->getRawMessage(), 'line' => $e->getStartLine() > 0 ? $e->getStartLine() : null], $errors->getErrors());
    if ($ast === null) {
        return ['rel' => $rel, 'status' => 'error', 'errors' => $errs ?: [['message' => 'parse failed', 'line' => null]]];
    }
    // Two passes: names must be fully resolved before the extractor summarises nested
    // expressions (e.g. `Foo::class` inside call arguments).
    $resolver = new NodeTraverser(new NameResolver(null, ['preserveOriginalNames' => false, 'replaceNodes' => true]));
    $ast = $resolver->traverse($ast);
    $x = new Extractor($rel);
    (new NodeTraverser($x))->traverse($ast);
    return array_merge(
        ['rel' => $rel, 'status' => $errs === [] ? 'ok' : 'partial', 'errors' => array_slice($errs, 0, 20), 'lines' => substr_count($code, "\n") + 1],
        $x->out,
    );
}

function main(array $argv): int
{
    if (!extension_loaded('tokenizer')) {
        fwrite(STDERR, "the PHP tokenizer extension is required by nikic/php-parser\n");
        return 3;
    }
    if (in_array('--info', $argv, true)) {
        $installed = json_decode((string) file_get_contents(__DIR__ . '/../vendor/composer/installed.json'), true);
        $pv = null;
        foreach ($installed['packages'] ?? [] as $p) {
            if ($p['name'] === 'nikic/php-parser') {
                $pv = $p['version'];
            }
        }
        echo json_encode([
            'extractor_version' => EXTRACTOR_VERSION,
            'php_version' => PHP_VERSION,
            'parser_version' => $pv,
            'internal_functions' => get_defined_functions()['internal'],
        ]), "\n";
        return 0;
    }
    $flags = JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES | JSON_PARTIAL_OUTPUT_ON_ERROR;
    while (($line = fgets(STDIN)) !== false) {
        $line = trim($line);
        if ($line === '') {
            continue;
        }
        $req = json_decode($line, true);
        if (!is_array($req) || !isset($req['path'], $req['rel'])) {
            fwrite(STDERR, "bad request line\n");
            return 2;
        }
        try {
            $res = extract_file((string) $req['path'], (string) $req['rel']);
        } catch (\Throwable $e) {
            $res = ['rel' => $req['rel'], 'status' => 'error', 'transient' => true, 'errors' => [['message' => 'extractor exception: ' . get_class($e) . ': ' . $e->getMessage(), 'line' => null]]];
        }
        $json = json_encode($res, $flags);
        if ($json === false) {
            $json = json_encode(['rel' => $req['rel'], 'status' => 'error', 'errors' => [['message' => 'json encode failed: ' . json_last_error_msg(), 'line' => null]]]);
        }
        echo $json, "\n";
        flush();
        gc_collect_cycles();
    }
    return 0;
}

exit(main($argv));
