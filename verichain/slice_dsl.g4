grammar slice_dsl;

// ============================================================================
// SFC-DSL v2 — tri-view domain-specific language for SFC orchestration
//
//   REQUEST    : the operator's service request — ordered VNF-type chain
//                plus QoS requirements (latency / bandwidth / reliability)
//   TOPOLOGY   : the candidate deployment — typed VNF instances with
//                cpu/mem demand and node placement, plus directed links
//                with bandwidth
//   STATE_FLOW : per-type packet-processing tag rules (REQUIRES/EMITS)
//
// The verifier checks the DEPLOYMENT against the INFRASTRUCTURE (capacity,
// security, affinity, anti-affinity, per-link caps, state-flow continuity)
// and against the REQUEST (chain faithfulness, QoS feasibility), using
// catalog data (per-type latency / reliability) owned by the infrastructure.
// ============================================================================

// --- Parser rules ---

config
    :   slice* EOF
    ;

slice
    :   'SLICE' ID '{' request topology state_flow '}'
    ;

// ---- REQUEST view (what the operator wants) ----

request
    :   'REQUEST' '{' 'CHAIN' '=' '[' vnf_type_list ']' qos_decl+ '}'
    ;

vnf_type_list
    :   VNF_TYPE (',' VNF_TYPE)*
    ;

qos_decl
    :   METRIC OP number unit?
    ;

number
    :   INT
    |   VALUE
    ;

unit
    :   ID
    |   PERCENT
    ;

// ---- TOPOLOGY view (the candidate deployment) ----

topology
    :   'TOPOLOGY' '{' vnf_decl+ link_decl* '}'
    ;

vnf_decl
    :   'VNF' ID ':' VNF_TYPE ',' 'cpu' '=' INT ',' 'mem' '=' INT ',' 'node' '=' NODE_ID
    ;

link_decl
    :   'LINK' ID '->' ID ',' 'bw' '=' INT
    ;

// ---- STATE_FLOW view (packet-processing behavior) ----

state_flow
    :   'STATE_FLOW' '{' state_rule+ '}'
    ;

state_rule
    :   VNF_TYPE ':' 'REQUIRES' '[' tag_list? ']' 'EMITS' '[' tag_list? ']'
    ;

tag_list
    :   TAG (',' TAG)*
    ;

// --- Lexer rules (keywords must precede ID) ---

SLICE       : 'SLICE';
REQUEST     : 'REQUEST';
CHAIN       : 'CHAIN';
TOPOLOGY    : 'TOPOLOGY';
STATE_FLOW  : 'STATE_FLOW';
REQUIRES    : 'REQUIRES';
EMITS       : 'EMITS';
VNF         : 'VNF';
LINK        : 'LINK';

METRIC      : 'LATENCY' | 'BANDWIDTH' | 'RELIABILITY';

VNF_TYPE    : 'Firewall' | 'DPI' | 'NAT' | 'LoadBalancer'
            | 'IDS' | 'Encryptor' | 'UPF' | 'VIDEO_OPT'
            ;

TAG         : 'RAW' | 'ENCRYPTED' | 'DECRYPTED' | 'CLEANSED'
            | 'INSPECTED' | 'QOS_TAGGED'
            ;

NODE_ID     : 'n' [0-9]+;

OP          : '<=' | '>=' | '==';
INT         : [0-9]+;
VALUE       : [0-9]+ ('.' [0-9]+)?;
PERCENT     : '%';

ID          : [a-zA-Z_][a-zA-Z_0-9]*;

WS          : [ \t\r\n]+ -> skip;
