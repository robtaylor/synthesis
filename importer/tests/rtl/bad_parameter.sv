// black boxes with parameters, such as sized_ram, aren't supported yet
(* blackbox *)
module sized_ram #(parameter WIDTH = 8) (input logic clk, input logic [WIDTH-1:0] d, output logic [WIDTH-1:0] q);
endmodule

module bad_parameter (input logic clk, input logic [3:0] d, output logic [3:0] q);
    sized_ram #(.WIDTH(4)) ram (.clk, .d, .q);
endmodule
