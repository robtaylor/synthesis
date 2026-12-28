// Structs, enums, packed and unpacked arrays, macros, initial values, clocks as data.
`define DOUBLE(x) ((x) + (x))
module structs (
    input  logic        clk, clk2, rst, sel,
    input  logic [1:0]  i,
    input  logic signed [7:0] d,
    output logic [15:0] o,
    output logic signed [9:0] tot, dbl,
    output logic [3:0]  st,
    output logic [7:0]  arr_o, div_o, picked,
    output logic        clk_seen, rst_seen
);
    typedef enum logic [1:0] {A, B, C} state_e;
    typedef struct packed { state_e s; logic signed [7:0] v; logic [5:0] rest; } pair_t;
    pair_t p;
    logic signed [7:0] arr [4];
    logic [7:0] powered = 8'h3c;
    logic halved;
    state_e state;
    always_ff @(posedge clk) begin
        p.v <= d;
        if (sel) p.s <= B; else p.s <= state;
        p.rest <= p.rest;
        arr[i] <= d;
        powered <= powered + 1;
    end
    always_ff @(posedge clk or posedge rst) if (rst) state <= A; else case (state) A: state <= B; B: state <= C; default: state <= A; endcase
    always_ff @(posedge clk or posedge rst) if (rst) halved <= 0; else halved <= ~halved;
    always_ff @(posedge halved or posedge rst) if (rst) div_o <= 0; else div_o <= div_o + 1;
    always_comb begin o = p; o[5:0] = 0; end
    assign tot = arr[0] + arr[1] + arr[2] - arr[3];
    assign dbl = `DOUBLE(d);
    assign st = {2'b0, state};
    assign arr_o = arr[i];
    assign picked = powered;
    assign clk_seen = clk2 & sel;
    assign rst_seen = rst;
endmodule
