// What can cross the boundary of a module that's kept: clocks, resets, signed values, loops that only exist for whole ports.
module gate_ (input logic clk, input logic en, output logic gclk, output logic level);
    assign gclk = clk & en;
    assign level = en;
endmodule
module resets_ (input logic rst_ni, input logic other, output logic rst_o, output logic rst_n_o);
    assign rst_o = ~rst_ni;
    assign rst_n_o = rst_ni & other;
endmodule
module accumulate_ #(parameter int W = 8) (
    input logic clk, input logic rst, input logic signed [W-1:0] d, input logic signed [3:0] k, input logic unused,
    output logic signed [W-1:0] q, output logic [W-1:0] copy, output logic open
);
    always_ff @(posedge clk or posedge rst) if (rst) q <= -5; else q <= q + d * k;
    assign copy = d;
    assign open = ^d;
endmodule
module low_ (input logic clk, input logic rst_n, input logic d, output logic q);
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) q <= 1'b0; else q <= d;
endmodule
// Two paths that share a port. They aren't a loop.
module pair_ (input logic [1:0] in, output logic [1:0] out);
    assign out[0] = ~in[0];
    assign out[1] = in[1];
endmodule
module middle_ (input logic clk, input logic rst_n, input logic [7:0] a, output logic [7:0] y, output logic z);
    logic rst;
    logic [7:0] pass;
    resets_ r (.rst_ni(rst_n), .other(1'b1), .rst_o(rst), .rst_n_o());
    accumulate_ #(.W(8)) acc (.clk, .rst, .d(a), .k(4'sd3), .unused(), .q(y), .copy(pass), .open());
    assign z = &pass;
endmodule
module boundaries (
    input logic clk, input logic en, input logic rst_n, input logic [7:0] a, input logic [7:0] b,
    output logic [7:0] y0, output logic [7:0] y1, output logic [1:0] z, output logic [2:0] q, output logic l, output logic p
);
    logic gclk;
    logic [1:0] in, out;
    gate_ g (.clk, .en, .gclk, .level(l));
    middle_ m0 (.clk, .rst_n, .a, .y(y0), .z(z[0]));
    middle_ m1 (.clk, .rst_n, .a(b), .y(y1), .z(z[1]));
    low_ x0 (.clk, .rst_n, .d(a[0]), .q(q[0]));
    low_ x1 (.clk(gclk), .rst_n, .d(a[1]), .q(q[1]));
    low_ x2 (.clk, .rst_n(1'b1), .d(a[2]), .q(q[2]));
    pair_ w (.in, .out);
    assign in = {out[0], a[3]};
    assign p = out[1];
endmodule
