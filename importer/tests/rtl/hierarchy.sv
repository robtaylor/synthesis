// Instances, parameters, generate loops and nets with several partial drivers.
module cell_ #(parameter int W = 4, parameter bit INV = 0) (input logic clk, input logic [W-1:0] a, output logic [W-1:0] y);
    logic [W-1:0] r;
    always_ff @(posedge clk) r <= a;
    assign y = INV ? ~r : r;
endmodule
module hierarchy (input logic clk, input logic [15:0] a, output logic [15:0] y, output logic [7:0] m);
    wire [15:0] t;
    for (genvar g = 0; g < 4; g++) begin : gen
        cell_ #(.W(4), .INV(g % 2)) u (.clk(clk), .a(a[4*g +: 4]), .y(t[4*g +: 4]));
    end
    assign y = t;
    cell_ #(8) w (.clk, .a(t[11:4]), .y(m));
endmodule
